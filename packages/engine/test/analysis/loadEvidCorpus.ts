/** [2026-09-17 E11 — B2 acceptance] Corpus I/O for the frozen `evid/` regression
 *  corpus — the loader the E11 replay asserts against.
 *
 *  Mirrors `loadHistoricalLedger.ts` (the Q5 backtest's I/O layer): parsing and
 *  file access live here so the replay test itself stays assertions-only.
 *
 *  THE SPLIT DECISION (handoff; owner: "you decide", repo-convention-grounded):
 *   · SMALL expectation artifacts (~165 KB) are COMMITTED in-repo at
 *     `test/fixtures/evid/` — tally2.txt, tally2_board.txt, index.txt,
 *     prices_sel*.txt, owner_prices.txt. They are the contract: present and
 *     sha256-stable, and the board + ladder-contract assertions NEVER skip.
 *   · HEAVY per-fixture dirs (sum/ cats/ dec/ scans/ fx/ — 120 fixtures each,
 *     ~52 MB) stay OUT of the repo behind `ORACLE_EVID_DIR`. When the env is
 *     unset the heavy stage SKIPS-WITH-MESSAGE (never a silent pass).
 *
 *  Every committed artifact is sha256-verified against MANIFEST.sha256. Any
 *  drift is an EXPLICIT event reported to the caller — never silent, because a
 *  mutated corpus silently re-baselines every downstream assertion.
 */
import { createHash } from "node:crypto";
import { existsSync, readdirSync, readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));

/** `packages/engine/test/fixtures/evid` — the in-repo frozen artifacts. */
export const EVID_FIXTURE_DIR = resolve(HERE, "..", "fixtures", "evid");

/** The heavy per-fixture dirs that live outside the repo behind ORACLE_EVID_DIR. */
export const HEAVY_EVID_DIRS = ["sum", "cats", "dec", "scans", "fx"] as const;
export type HeavyEvidDir = (typeof HEAVY_EVID_DIRS)[number];

export interface EvidIndexRow {
  id: string;
  /** Column headed "tier" carries the LEAGUE name (e.g. "Brasileiro Serie B"). */
  league: string;
  ko: string;
  status: string;
  /** Market count as printed (may be comma-grouped, e.g. "1,178"). */
  markets: string;
  blen: string;
}

export interface EvidTallyRow {
  id: string;
  ko: string;
  /** `mkts` column — EMPTY board-wide in the 09-13 corpus (a corpus fact:
   *  pricedRows is therefore 0 everywhere, which is why SUPPRESSION/CORNERS
   *  never seat in the replay and the Niger-Tornadoes precedent is live). */
  mkts: string;
  /** GOALS indicator count (fractional for HALF-credit rungs: 3.5 etc). */
  goals: number;
  ht: number;
  corners: number;
  /** Raw evidence cells kept verbatim — the replay parses THESE, so grammar
   *  drift in the corpus is caught rather than normalised away. */
  goalsDetail: string;
  suppressionDetail: string;
  htDetail: string;
  cornersDetail: string;
  cornersDebug: string;
  flags: string;
}

export interface EvidPriceOutcome {
  label: string;
  odds: string;
}

export interface EvidPriceRow {
  fixtureId: string;
  /** Market text with any line already embedded (e.g. "Asian Handicap -1.5"). */
  market: string;
  /** The `[Main]` / `[Goals]` / `[Half]` tag, when rendered. */
  group: string | null;
  /** The `(total=2.5)` / `(hcp=-1.5)` specifier, when rendered. */
  params: string | null;
  outcomes: EvidPriceOutcome[];
  /** Source filename — drift triage needs to know which capture it came from. */
  source: string;
  line: number;
}

export interface EvidCorpus {
  /** sha256 drift against MANIFEST.sha256 — MUST be empty (asserted). */
  drift: string[];
  /** Manifest entries with no file on disk. */
  missing: string[];
  index: EvidIndexRow[];
  /** tally2.txt — ALL fixtures (120 rows in the 09-13 corpus). */
  tally: EvidTallyRow[];
  /** tally2_board.txt — the BOARDED subset (44 rows in the 09-13 corpus). */
  board: EvidTallyRow[];
  prices: EvidPriceRow[];
  ownerPrices: EvidPriceRow[];
  /** Status mix over index.txt — the frozen V-2 invariant (77/24/18/1). */
  statusMix: Record<string, number>;
}

export interface HeavyEvidLoad {
  available: boolean;
  /** Why it is unavailable, when it is (printed by the replay, never swallowed). */
  reason?: string;
  dir?: string;
  /** Per-dir fixture file counts, keyed by dir name, when available. */
  counts?: Partial<Record<HeavyEvidDir, number>>;
}

/** Strip every BOM anywhere in the text — the corpus artifacts were assembled by
 *  concatenation and carry U+FEFF both leading and mid-file. */
function stripBom(s: string): string {
  return s.replace(/\uFEFF/g, "");
}

function readText(path: string): string {
  return stripBom(readFileSync(path, "utf8"));
}

/** sha256 of a file's raw bytes (NOT of the BOM-stripped text — the manifest
 *  pins the bytes on disk). */
export function sha256File(path: string): string {
  return createHash("sha256").update(readFileSync(path)).digest("hex");
}

/** sha256 of the same bytes with CRLF collapsed to LF — the PLATFORM-STABLE view.
 *  `.gitattributes` pins this tree to `* text=auto eol=lf`, so MANIFEST.sha256
 *  must be hashed over LF bytes; a manifest generated from a CRLF worktree
 *  verifies on the Windows dev box and drifts on CI's LF checkout. That exact
 *  incident (6 entries, 2026-09-28) is why `evidCorpusReplay.test.ts` asserts
 *  this view too — it fails locally on the box that would reintroduce it.
 *  latin1 in/out is a byte-preserving round-trip (no UTF-8 re-encoding). */
export function sha256FileLf(path: string): string {
  const lf = readFileSync(path).toString("latin1").replace(/\r\n/g, "\n");
  return createHash("sha256").update(lf, "latin1").digest("hex");
}

/** Parse MANIFEST.sha256 → Map<filename, sha256>. `#` lines and blanks ignored. */
export function readEvidManifest(dir = EVID_FIXTURE_DIR): Map<string, string> {
  const path = join(dir, "MANIFEST.sha256");
  const out = new Map<string, string>();
  if (!existsSync(path)) return out;
  for (const raw of readText(path).split(/\r?\n/)) {
    const line = raw.trim();
    if (line === "" || line.startsWith("#")) continue;
    const m = line.match(/^([0-9a-f]{64})\s+(.+)$/i);
    if (!m) continue;
    out.set((m[2] ?? "").trim(), (m[1] ?? "").toLowerCase());
  }
  return out;
}

/** Verify every manifest entry against the bytes on disk. */
export function verifyEvidManifest(dir = EVID_FIXTURE_DIR): {
  drift: string[];
  missing: string[];
} {
  const drift: string[] = [];
  const missing: string[] = [];
  for (const [name, expected] of readEvidManifest(dir)) {
    const path = join(dir, name);
    if (!existsSync(path)) {
      missing.push(name);
      continue;
    }
    const actual = sha256File(path);
    if (actual !== expected) drift.push(`${name}: expected ${expected}, got ${actual}`);
  }
  return { drift, missing };
}

/** Split one corpus row on the frozen ` | ` cell separator, trimming cells. */
function cells(line: string): string[] {
  return line.split(" | ").map((c) => c.trim());
}

/** A numeric cell, or NaN when the cell is not a number. */
function num(cell: string | undefined): number {
  const v = Number.parseFloat(cell ?? "");
  return Number.isFinite(v) ? v : Number.NaN;
}

/** Parse index.txt (header on line 1): id | league | KO | status | markets | BLEN. */
export function parseEvidIndex(text: string): EvidIndexRow[] {
  const lines = text.split(/\r?\n/).filter((l) => l.trim() !== "");
  const out: EvidIndexRow[] = [];
  for (const [i, line] of lines.entries()) {
    if (i === 0 && /^id\s*\|/.test(line)) continue; // header
    const c = cells(line);
    if (c.length < 6 || !c[0]) continue;
    out.push({
      id: c[0] ?? "",
      league: c[1] ?? "",
      ko: c[2] ?? "",
      status: c[3] ?? "",
      markets: c[4] ?? "",
      blen: c[5] ?? "",
    });
  }
  return out;
}

/** Parse tally2.txt / tally2_board.txt — SAME 12-column grammar; tally2.txt has a
 *  header row, tally2_board.txt does NOT (both handled). */
export function parseEvidTally(text: string): EvidTallyRow[] {
  const lines = text.split(/\r?\n/).filter((l) => l.trim() !== "");
  const out: EvidTallyRow[] = [];
  for (const [i, line] of lines.entries()) {
    if (i === 0 && /^id\s*\|/.test(line)) continue; // header
    const c = cells(line);
    if (c.length < 11 || !c[0]) continue;
    out.push({
      id: c[0] ?? "",
      ko: c[1] ?? "",
      mkts: c[2] ?? "",
      goals: num(c[3]),
      ht: num(c[4]),
      corners: num(c[5]),
      goalsDetail: c[6] ?? "",
      suppressionDetail: c[7] ?? "",
      htDetail: c[8] ?? "",
      cornersDetail: c[9] ?? "",
      cornersDebug: c[10] ?? "",
      flags: c[11] ?? "",
    });
  }
  return out;
}

/** One rendered market line:
 *  `Over/Under [Main] (total=2) - Over 2: 1.14 | Under 2: 5.60`
 *  The `[group]` and `(params)` parts are both optional (owner_prices.txt has
 *  lines without params), and the market text itself may embed a line
 *  ("Asian Handicap -1.5"), so the ` - ` separator requires spaces on BOTH sides. */
const PRICE_LINE =
  /^(?<market>.+?)(?:\s+\[(?<group>[^\]]+)\])?(?:\s+\((?<params>[^)]*)\))?\s+-\s+(?<outs>.+)$/;

/** Parse one catalogue capture (prices_sel.txt / prices_sel2.txt / owner_prices.txt).
 *  Sections open with `==== <fixtureId> ====`; the `==== SLATE-ABSENCE GREP ====`
 *  trailer in owner_prices.txt carries no `fxr-` id and is therefore skipped. */
export function parseEvidPrices(text: string, source: string): EvidPriceRow[] {
  const out: EvidPriceRow[] = [];
  let fixtureId: string | null = null;
  for (const [i, raw] of text.split(/\r?\n/).entries()) {
    const line = raw.trim();
    const sec = line.match(/^====\s*(.+?)\s*====$/);
    if (sec) {
      const name = (sec[1] ?? "").trim();
      fixtureId = /^fxr-/.test(name) ? name : null;
      continue;
    }
    if (fixtureId === null || line === "") continue;
    const m = line.match(PRICE_LINE);
    if (!m) continue;
    const g = m.groups ?? {};
    const outcomes: EvidPriceOutcome[] = [];
    for (const part of (g.outs ?? "").split(" | ")) {
      const om = part.match(/^(?<label>.+?):\s*(?<odds>[\d.]+)$/);
      if (om) {
        outcomes.push({ label: (om.groups?.label ?? "").trim(), odds: om.groups?.odds ?? "" });
      }
    }
    out.push({
      fixtureId,
      market: (g.market ?? "").trim(),
      group: g.group ? g.group.trim() : null,
      params: g.params ? g.params.trim() : null,
      outcomes,
      source,
      line: i + 1,
    });
  }
  return out;
}

/** Load the in-repo frozen corpus. Never throws on drift — drift is RETURNED so
 *  the replay can fail loudly with the exact filename + both hashes. */
export function loadEvidCorpus(dir = EVID_FIXTURE_DIR): EvidCorpus {
  const { drift, missing } = verifyEvidManifest(dir);
  const index = parseEvidIndex(readText(join(dir, "index.txt")));
  const tally = parseEvidTally(readText(join(dir, "tally2.txt")));
  const board = parseEvidTally(readText(join(dir, "tally2_board.txt")));
  const prices = [
    ...parseEvidPrices(readText(join(dir, "prices_sel.txt")), "prices_sel.txt"),
    ...parseEvidPrices(readText(join(dir, "prices_sel2.txt")), "prices_sel2.txt"),
  ];
  const ownerPrices = parseEvidPrices(readText(join(dir, "owner_prices.txt")), "owner_prices.txt");
  const statusMix: Record<string, number> = {};
  for (const r of index) statusMix[r.status] = (statusMix[r.status] ?? 0) + 1;
  return { drift, missing, index, tally, board, prices, ownerPrices, statusMix };
}

/** Count files at DEPTH 1 in a dir — deliberately non-recursive and
 *  symlink-non-following (the `.claude/worktrees` lesson: naive recursive globs
 *  hang 300 s+ on a symlink cycle). */
function countFilesDepth1(dir: string): number {
  return readdirSync(dir, { withFileTypes: true }).filter((e) => e.isFile()).length;
}

/** The out-of-repo heavy dirs behind ORACLE_EVID_DIR. Unset ⇒ skip-with-message
 *  (never a silent pass). */
export function loadHeavyEvidDirs(env: NodeJS.ProcessEnv = process.env): HeavyEvidLoad {
  const dir = env.ORACLE_EVID_DIR;
  if (!dir || dir.trim() === "") {
    return {
      available: false,
      reason:
        "ORACLE_EVID_DIR unset — heavy evid dirs (sum/ cats/ dec/ scans/ fx/) are out-of-repo by the E11 split decision; per-fixture heavy stages SKIPPED",
    };
  }
  const abs = resolve(dir);
  if (!existsSync(abs)) {
    return {
      available: false,
      reason: `ORACLE_EVID_DIR=${abs} does not exist — heavy stages SKIPPED`,
    };
  }
  const counts: Partial<Record<HeavyEvidDir, number>> = {};
  for (const name of HEAVY_EVID_DIRS) {
    const p = join(abs, name);
    if (!existsSync(p)) {
      return {
        available: false,
        reason: `ORACLE_EVID_DIR=${abs} is missing the '${name}/' dir — heavy stages SKIPPED`,
      };
    }
    counts[name] = countFilesDepth1(p);
  }
  return { available: true, dir: abs, counts };
}
