/** Build-freshness watchdog — flags any workspace package whose dist/ no longer
 *  matches the source it was built from, i.e. a `pnpm build` was skipped or
 *  forgotten before this deploy started.
 *
 *  CONTENT is the truth source, not mtime. A build stamp written at build time
 *  (`<pkg>/dist/.build-stamp.json`) records the sha256 of every file the build
 *  emitted plus the sha256 of that package's src/ tree at build time. The check
 *  re-hashes both trees and compares:
 *
 *    dist content differs from the stamp  => STALE        (WARN — a real defect)
 *    src content changed since the stamp  => STALE        (WARN — rebuild needed)
 *    both match, dist mtimes look old     => CACHE_REPLAY (INFO — not a defect)
 *    both match, mtimes sane              => FRESH        (INFO)
 *
 *  CACHE_REPLAY exists because turbo replays cached `dist/**` output and
 *  restores each file's ORIGINAL mtime — so a perfectly fresh build can look
 *  ancient next to a checkout-time src mtime. That is not a defect (the content
 *  is bit-identical to what the build produced), so it is logged at INFO and
 *  never returned as a warning. Evidence: on 2026-10-21 a false STALE cost an
 *  hour of investigation and was only cleared by `pnpm turbo run build --force`.
 *  Because the stamp lives inside dist/, turbo caches and restores it together
 *  with the output, so a replay reproduces {content, stamp} exactly and lands on
 *  FRESH/CACHE_REPLAY instead of crying stale.
 *
 *  Without a stamp (package built before this existed, or a build script that
 *  doesn't write one yet) the check degrades to the previous behaviour, backwards
 *  compatible: the newest dist/ mtime against the last git commit touching that
 *  package's src/. Git commit time rather than src mtimes there because a `git
 *  pull` rewrites src mtimes to checkout time; the deliberate trade is that
 *  uncommitted local src edits don't trip the legacy mode (the stamp mode does
 *  catch them, as a src-content change). When git is unavailable (missing
 *  binary, not a repo) it falls back to the old src-vs-dist mtime comparison
 *  with one stderr note so logs show which mode ran.
 *
 *  Writing the stamp is a build-step job: call writeBuildStamp(repoRoot), or run
 *  this module directly (`node dist/buildFreshness.js`, which stamps the cwd) —
 *  one appended command in a package's build script.
 *
 *  Never throws — diagnoseBuildFreshness/checkBuildFreshness degrade to [] plus
 *  one stderr line on any fs error, so a misread here can never block worker
 *  startup (mirrors every other best-effort check in this app, e.g.
 *  effectiveConfig.ts's printEffectiveConfig). Logging goes to stderr via
 *  process.stderr.write, not console (biome noConsole). */

import { execFileSync } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync, readdirSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { join } from "node:path";

const WORKSPACE_GROUPS = ["packages", "apps"] as const;
const STALE_THRESHOLD_MS = 60_000; // src newer than dist by more than this = stale
const STAMP_FILE_NAME = ".build-stamp.json";
const STAMP_VERSION = 1;
/** Guard against a pathological tree (a stray multi-GB fixture) turning the
 *  startup check into a long read: past this many bytes per tree the digest is
 *  "unavailable" and the caller falls back to the legacy mtime comparison. */
const MAX_HASH_BYTES = 64 * 1024 * 1024;
/** How many differing dist paths a STALE message names before summarising. */
const MAX_NAMED_DIFFS = 3;
const NO_EXCLUDES: ReadonlySet<string> = new Set<string>();
const STAMP_EXCLUDES: ReadonlySet<string> = new Set<string>([STAMP_FILE_NAME]);

/** What the watchdog concluded for one package. Only STALE is a defect. */
export type BuildFreshnessVerdict = "FRESH" | "STALE" | "CACHE_REPLAY";

/** Which signal produced the verdict — `stamp` is the content-based path. */
export type BuildFreshnessEvidence = "stamp" | "git" | "mtime";

/** How the verdict must be logged: only WARN may reach an alert. */
export type BuildFreshnessLogLevel = "INFO" | "WARN";

export interface BuildFreshnessDiagnosis {
  /** package.json's "name", e.g. "@oracle/engine" (falls back to the path). */
  readonly packageName: string;
  readonly verdict: BuildFreshnessVerdict;
  readonly evidence: BuildFreshnessEvidence;
  readonly level: BuildFreshnessLogLevel;
  /** Human-readable detail, e.g. "dist STALE (src > dist by 4200s)". */
  readonly detail: string;
}

/** One workspace package that has both src/ and dist/ — packages missing either
 *  have nothing to compare and are skipped (unchanged pre-stamp semantics). */
interface WorkspacePackage {
  readonly group: string;
  readonly dirName: string;
  readonly srcDir: string;
  readonly distDir: string;
}

/** Per-file sha256 map plus the combined tree digest derived from it. */
interface TreeDigest {
  readonly digest: string;
  readonly files: Readonly<Record<string, string>>;
  readonly bytes: number;
}

/** Contents of `<pkg>/dist/.build-stamp.json`, written by writeBuildStamp. */
interface BuildStamp {
  readonly version: number;
  readonly builtAt: string;
  readonly distDigest: string;
  readonly srcDigest: string;
  readonly files: Readonly<Record<string, string>>;
}

let staleBuildNote: string | undefined;

/** Newest mtime (ms since epoch) of any file found recursively under `dir`,
 *  ignoring entries named in `exclude` (the stamp is not evidence: turbo
 *  restores its mtime together with the output it describes). Returns null when
 *  the directory is empty, unreadable, or doesn't exist — callers treat null as
 *  "nothing to compare" rather than "definitely fresh". */
function newestMtimeMs(dir: string, exclude: ReadonlySet<string> = NO_EXCLUDES): number | null {
  let entries: import("node:fs").Dirent[];
  try {
    entries = readdirSync(dir, { withFileTypes: true });
  } catch {
    return null;
  }
  let newest: number | null = null;
  for (const entry of entries) {
    if (exclude.has(entry.name)) continue;
    const full = join(dir, entry.name);
    if (entry.isDirectory()) {
      const sub = newestMtimeMs(full, exclude);
      if (sub !== null && (newest === null || sub > newest)) newest = sub;
    } else if (entry.isFile()) {
      try {
        const mtime = statSync(full).mtimeMs;
        if (newest === null || mtime > newest) newest = mtime;
      } catch {
        /* unreadable file — skip, don't fail the whole walk */
      }
    }
  }
  return newest;
}

/** Recursively hashes every regular file under `dir`, keyed by forward-slash
 *  path relative to `dir`. Writes into `out` and returns false when the
 *  MAX_HASH_BYTES budget is blown (caller then treats the digest as
 *  unavailable). Unreadable files are skipped rather than failing the walk,
 *  matching newestMtimeMs. */
function collectFileDigests(
  dir: string,
  relBase: string,
  exclude: ReadonlySet<string>,
  out: Map<string, string>,
  budget: { bytes: number }
): boolean {
  let entries: import("node:fs").Dirent[];
  try {
    entries = readdirSync(dir, { withFileTypes: true });
  } catch {
    return true; // vanished/unreadable subtree — nothing to add
  }
  // Sorted so the walk (and therefore every log line) is deterministic.
  entries.sort((a, b) => (a.name < b.name ? -1 : a.name > b.name ? 1 : 0));
  for (const entry of entries) {
    const rel = relBase === "" ? entry.name : `${relBase}/${entry.name}`;
    if (exclude.has(rel)) continue;
    const full = join(dir, entry.name);
    if (entry.isDirectory()) {
      if (!collectFileDigests(full, rel, exclude, out, budget)) return false;
    } else if (entry.isFile()) {
      try {
        const bytes = readFileSync(full);
        budget.bytes += bytes.byteLength;
        if (budget.bytes > MAX_HASH_BYTES) return false;
        out.set(rel, createHash("sha256").update(bytes).digest("hex"));
      } catch {
        /* unreadable file — skip, don't fail the whole walk */
      }
    }
  }
  return true;
}

/** Content digest of a whole tree: per-file sha256 keyed by relative path, plus
 *  one combined sha256 over (path, digest) pairs so a single string identifies
 *  the tree. Content only — never mtime or size metadata — so a turbo cache
 *  replay (which restores original mtimes) cannot change it. Returns null when
 *  the tree is empty, unreadable, or over the hash budget. */
function treeDigest(dir: string, exclude: ReadonlySet<string>): TreeDigest | null {
  const found = new Map<string, string>();
  const budget = { bytes: 0 };
  if (!collectFileDigests(dir, "", exclude, found, budget)) return null;
  if (found.size === 0) return null; // empty dist/ = nothing to compare
  const paths = [...found.keys()].sort();
  const combined = createHash("sha256");
  // Null-prototype map so a dist file literally named "__proto__" still lands
  // in the stamp instead of mutating the object's prototype.
  const files = Object.create(null) as Record<string, string>;
  for (const rel of paths) {
    const hash = found.get(rel) as string;
    files[rel] = hash;
    combined.update(`${rel}\0${hash}\n`);
  }
  return { digest: combined.digest("hex"), files, bytes: budget.bytes };
}

function stampPath(distDir: string): string {
  return join(distDir, STAMP_FILE_NAME);
}

/** Reads and validates `<pkg>/dist/.build-stamp.json`. Returns null when it is
 *  missing, unparseable, or from a different STAMP_VERSION — every null means
 *  "no stamp" and sends the caller down the backwards-compatible mtime path. */
function readBuildStamp(distDir: string): BuildStamp | null {
  let parsed: unknown;
  try {
    parsed = JSON.parse(readFileSync(stampPath(distDir), "utf8"));
  } catch {
    return null;
  }
  if (typeof parsed !== "object" || parsed === null) return null;
  const candidate = parsed as Partial<BuildStamp>;
  if (candidate.version !== STAMP_VERSION) return null;
  if (typeof candidate.distDigest !== "string" || typeof candidate.srcDigest !== "string") {
    return null;
  }
  const files = candidate.files;
  if (typeof files !== "object" || files === null) return null;
  for (const [rel, hash] of Object.entries(files)) {
    if (typeof hash !== "string") return null;
    if (rel.length === 0) return null;
  }
  return {
    version: STAMP_VERSION,
    builtAt: typeof candidate.builtAt === "string" ? candidate.builtAt : "",
    distDigest: candidate.distDigest,
    srcDigest: candidate.srcDigest,
    files: files as Record<string, string>,
  };
}

/** Names the differing dist paths for a STALE message: modified, added, missing
 *  against the stamp's own file map (capped, then summarised). */
function describeDistDiff(
  stamped: Readonly<Record<string, string>>,
  actual: Readonly<Record<string, string>>
): string {
  const modified: string[] = [];
  const missing: string[] = [];
  const added: string[] = [];
  for (const [rel, hash] of Object.entries(stamped)) {
    if (!Object.hasOwn(actual, rel)) missing.push(rel);
    else if (actual[rel] !== hash) modified.push(rel);
  }
  for (const rel of Object.keys(actual)) {
    if (!Object.hasOwn(stamped, rel)) added.push(rel);
  }
  const parts: string[] = [];
  if (modified.length > 0) parts.push(`${formatPaths(modified)} modified`);
  if (added.length > 0) parts.push(`${formatPaths(added)} added`);
  if (missing.length > 0) parts.push(`${formatPaths(missing)} missing`);
  return parts.length > 0 ? parts.join(", ") : "file digests differ";
}

function formatPaths(names: readonly string[]): string {
  const sorted = [...names].sort();
  if (sorted.length <= MAX_NAMED_DIFFS) return sorted.join(", ");
  const shown = sorted.slice(0, MAX_NAMED_DIFFS).join(", ");
  return `${shown} +${sorted.length - MAX_NAMED_DIFFS} more`;
}

/** Every workspace package dir that has both src/ and dist/. Missing packages/
 *  or apps/ groups simply yield nothing. */
function workspacePackages(repoRoot: string): WorkspacePackage[] {
  const packages: WorkspacePackage[] = [];
  for (const group of WORKSPACE_GROUPS) {
    const groupDir = join(repoRoot, group);
    let pkgDirs: string[];
    try {
      pkgDirs = readdirSync(groupDir, { withFileTypes: true })
        .filter((e) => e.isDirectory())
        .map((e) => e.name);
    } catch {
      continue; // no packages/ or apps/ dir in this repoRoot — nothing to scan
    }
    for (const dirName of pkgDirs) {
      const pkgRoot = join(groupDir, dirName);
      const srcDir = join(pkgRoot, "src");
      const distDir = join(pkgRoot, "dist");
      if (!existsSync(srcDir) || !existsSync(distDir)) continue; // skip missing
      packages.push({ group, dirName, srcDir, distDir });
    }
  }
  return packages;
}

/** Epoch ms of the last commit touching `relPath` (forward-slash pathspec),
 *  or null when git is unavailable, times out, errors, or the path has no
 *  commit history — callers fall back to the mtime comparison on null. */
function lastCommitMs(repoRoot: string, relPath: string): number | null {
  try {
    const out = execFileSync("git", ["log", "-1", "--format=%ct", "--", relPath], {
      cwd: repoRoot,
      timeout: 5_000,
      stdio: ["ignore", "pipe", "ignore"],
    })
      .toString()
      .trim();
    if (!/^\d+$/.test(out)) return null;
    return Number(out) * 1000;
  } catch {
    return null;
  }
}

/** package.json's "name" field (e.g. "@oracle/engine") for the warning label,
 *  falling back to the "<group>/<dirName>" path when unreadable — the
 *  freshness signal itself is what matters, not the label. */
function packageName(repoRoot: string, group: string, dirName: string): string {
  try {
    const pkg = JSON.parse(
      readFileSync(join(repoRoot, group, dirName, "package.json"), "utf8")
    ) as { name?: string };
    return pkg.name ?? `${group}/${dirName}`;
  } catch {
    return `${group}/${dirName}`;
  }
}

/** Verdict for one package when a build stamp exists: content decides, mtime is
 *  only a tie-breaker between FRESH and CACHE_REPLAY.
 *
 *  Returns null when there is nothing to compare (empty/unreadable dist or src,
 *  or the hash budget was blown) — the same "skip, don't guess" semantics the
 *  mtime walk always had. */
function diagnoseFromStamp(
  pkg: WorkspacePackage,
  name: string,
  stamp: BuildStamp
): BuildFreshnessDiagnosis | null {
  const dist = treeDigest(pkg.distDir, STAMP_EXCLUDES);
  if (dist === null) return null;
  const src = treeDigest(pkg.srcDir, NO_EXCLUDES);
  if (src === null) return null;

  if (dist.digest !== stamp.distDigest) {
    const diff = describeDistDiff(stamp.files, dist.files);
    return {
      packageName: name,
      verdict: "STALE",
      evidence: "stamp",
      level: "WARN",
      detail: `dist STALE (dist content differs from build stamp: ${diff})`,
    };
  }
  if (src.digest !== stamp.srcDigest) {
    return {
      packageName: name,
      verdict: "STALE",
      evidence: "stamp",
      level: "WARN",
      detail: "dist STALE (src content changed since the build stamp was written)",
    };
  }

  // Content is bit-identical to what the build produced, so nothing here is
  // stale. Old dist mtimes beside newer src mtimes are the cache-replay shape.
  const newestSrc = newestMtimeMs(pkg.srcDir);
  const newestDist = newestMtimeMs(pkg.distDir, STAMP_EXCLUDES);
  const driftMs = newestSrc === null || newestDist === null ? 0 : newestSrc - newestDist;
  if (driftMs > STALE_THRESHOLD_MS) {
    const seconds = Math.round(driftMs / 1000);
    return {
      packageName: name,
      verdict: "CACHE_REPLAY",
      evidence: "stamp",
      level: "INFO",
      detail: `dist CACHE_REPLAY (content matches build stamp; dist mtime older than src by ${seconds}s — turbo cache restore, not stale)`,
    };
  }
  return {
    packageName: name,
    verdict: "FRESH",
    evidence: "stamp",
    level: "INFO",
    detail: "dist FRESH (content matches build stamp)",
  };
}
/** Backwards-compatible path for packages with no usable build stamp: newest
 *  dist/ mtime against the last git commit touching src/, falling back to src
 *  mtimes when git is unavailable (`noteFallback` logs that once per scan).
 *  Wording is byte-identical to the pre-stamp implementation. */
function diagnoseFromMtime(
  pkg: WorkspacePackage,
  name: string,
  repoRoot: string,
  noteFallback: () => void
): BuildFreshnessDiagnosis | null {
  let referenceMs = lastCommitMs(repoRoot, `${pkg.group}/${pkg.dirName}/src`);
  let evidence: BuildFreshnessEvidence = "git";
  if (referenceMs === null) {
    noteFallback();
    referenceMs = newestMtimeMs(pkg.srcDir);
    evidence = "mtime";
  }
  // The stamp is metadata, never evidence about the age of the compiled output:
  // exclude it here too, so a stale-but-unparseable stamp can't mask staleness
  // by being the newest file in dist/.
  const newestDist = newestMtimeMs(pkg.distDir, STAMP_EXCLUDES);
  if (referenceMs === null || newestDist === null) return null;

  const deltaMs = referenceMs - newestDist;
  if (deltaMs > STALE_THRESHOLD_MS) {
    return {
      packageName: name,
      verdict: "STALE",
      evidence,
      level: "WARN",
      detail: `dist STALE (src > dist by ${Math.round(deltaMs / 1000)}s)`,
    };
  }
  return {
    packageName: name,
    verdict: "FRESH",
    evidence,
    level: "INFO",
    detail: `dist FRESH (src not newer than dist by more than ${STALE_THRESHOLD_MS / 1000}s)`,
  };
}

/** Scans packages/* and apps/* and returns one diagnosis per comparable package
 *  (FRESH included, so callers can log or assert on all three verdicts).
 *  Content-based via the build stamp where one exists, git/mtime otherwise.
 *  Never throws — degrades to [] plus one stderr line. */
export function diagnoseBuildFreshness(repoRoot: string): BuildFreshnessDiagnosis[] {
  try {
    const diagnoses: BuildFreshnessDiagnosis[] = [];
    let notedFallback = false;
    const noteFallback = () => {
      if (notedFallback) return;
      notedFallback = true;
      process.stderr.write(
        "[build-freshness] git unavailable — falling back to mtime comparison\n"
      );
    };
    for (const pkg of workspacePackages(repoRoot)) {
      const name = packageName(repoRoot, pkg.group, pkg.dirName);
      const stamp = readBuildStamp(pkg.distDir);
      const diagnosis =
        stamp === null
          ? diagnoseFromMtime(pkg, name, repoRoot, noteFallback)
          : diagnoseFromStamp(pkg, name, stamp);
      if (diagnosis !== null) diagnoses.push(diagnosis);
    }
    return diagnoses;
  } catch (err) {
    process.stderr.write(
      `[build-freshness] check failed: ${err instanceof Error ? err.message : String(err)}\n`
    );
    return [];
  }
}

/** Startup entry point (index.ts). Returns one WARN string per genuinely stale
 *  package and nothing else — a CACHE_REPLAY is *not* a defect, so it is logged
 *  at INFO here and never returned, which keeps it out of index.ts's WARN loop
 *  and out of the Telegram stale-build note. Empty array when everything's
 *  fresh or the scan itself failed. */
export function checkBuildFreshness(repoRoot: string): string[] {
  const warnings: string[] = [];
  for (const diagnosis of diagnoseBuildFreshness(repoRoot)) {
    if (diagnosis.verdict === "STALE") {
      warnings.push(`${diagnosis.packageName} ${diagnosis.detail}`);
    } else if (diagnosis.verdict === "CACHE_REPLAY") {
      process.stderr.write(`[build-freshness] INFO ${diagnosis.packageName} ${diagnosis.detail}\n`);
    }
  }
  return warnings;
}

/** Build-step companion: writes `<pkg>/dist/.build-stamp.json` for every package
 *  with a dist/, recording the dist content digest, the src content digest, and
 *  the per-file map used to explain a later mismatch. Run it right after `tsc`
 *  (or `node dist/buildFreshness.js`, which stamps the cwd). It lives inside
 *  dist/ on purpose, so turbo caches and restores it with the output it
 *  describes. Returns the stamped paths (empty when nothing was buildable or
 *  readable); never throws. */
export function writeBuildStamp(repoRoot: string): string[] {
  const written: string[] = [];
  try {
    for (const pkg of workspacePackages(repoRoot)) {
      const dist = treeDigest(pkg.distDir, STAMP_EXCLUDES);
      const src = treeDigest(pkg.srcDir, NO_EXCLUDES);
      if (dist === null || src === null) continue; // nothing to stamp
      const stamp: BuildStamp = {
        version: STAMP_VERSION,
        builtAt: new Date().toISOString(),
        distDigest: dist.digest,
        srcDigest: src.digest,
        files: dist.files,
      };
      try {
        writeFileSync(stampPath(pkg.distDir), `${JSON.stringify(stamp, null, 2)}\n`, "utf8");
        written.push(`${pkg.group}/${pkg.dirName}/dist/${STAMP_FILE_NAME}`);
      } catch {
        /* read-only dist/ — skip; the next check just uses the mtime path */
      }
    }
  } catch (err) {
    process.stderr.write(
      `[build-freshness] stamp write failed: ${err instanceof Error ? err.message : String(err)}\n`
    );
  }
  return written;
}

// Build-step CLI: `node dist/buildFreshness.js` stamps the cwd. Guarded on
// argv[1] so plain imports (index.ts, vitest) never write anything.
if (process.argv[1]?.replace(/\\/g, "/").split("/").pop() === "buildFreshness.js") {
  const stamped = writeBuildStamp(process.cwd());
  process.stderr.write(`[build-freshness] wrote ${stamped.length} build stamp(s)\n`);
}

/** Stashes the joined warning summary so the report path (run later in the same
 *  process, well after index.ts's startup check) can surface it on the
 *  Telegram summary without re-running the fs walk. Process-lifetime only —
 *  reset each restart by index.ts's startup call, never persisted to disk. */
export function setStaleBuildNote(note: string | undefined): void {
  staleBuildNote = note;
}

export function getStaleBuildNote(): string | undefined {
  return staleBuildNote;
}
