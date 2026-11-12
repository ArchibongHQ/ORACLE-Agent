/** [2026-11-11] `--recodes` — re-issue the booking codes a delivered day is
 *  MISSING, without rebuilding the day.
 *
 *  On 2026-11-11 a ~4.5-minute DNS outage during the board re-price left every
 *  slip that draws from those events unbooked: `.tmp/booking_2026-11-11.json`
 *  held one code (LOWCONF, the slip made of non-board events) and thirteen
 *  "no picks could be mapped" tickets. The board itself was fine and every leg
 *  was still pre-kickoff, so re-running the whole engine to get the codes would
 *  have been hours of work for a result the on-disk artifacts already describe.
 *
 *  This tool does the narrow version:
 *    1. read the day's booking artifact and find the kinds that were DUE a code
 *       and did not get one;
 *    2. re-book ONLY those kinds from the method file (`onlyKinds`) — a kind that
 *       already carries a code is never re-booked, so the owner can never be
 *       handed a second code for a slip they already hold;
 *    3. merge the fresh tickets into the old artifact (old tickets and codes are
 *       kept byte-for-byte, the artifact records the re-code with its reason);
 *    4. re-render the HTML from the day's JSON artifact with the same renderer
 *       prep/split/gzip policy the pipeline uses.
 *
 *  It never touches the engine, the board, the re-price, the slips' membership or
 *  the kickoff gates. Sending the result is the caller's job (`apps/worker`'s
 *  `--recodes` flag owns the ledger + Telegram delivery, with its reason).
 */
import { existsSync, readFileSync, writeFileSync, mkdirSync } from "node:fs";
import { join } from "node:path";
import {
  bookDirectiveSlips,
  type DirectiveBookingDeps,
  type DirectiveBookingOutcome,
  directiveBookingArtifact,
  isDirectiveEngineMeta,
  loadDirectiveInputs,
  renderTop39Html,
  type RenderTop39Result,
} from "./top39Pipeline.js";
import { loadBookingSafetyParams } from "./reprice.js";

/** One kind the day was due a code for and did not get. */
export interface MissingCode {
  kind: string;
  reason: string;
}

/** Ticket shapes are the artifact's own — read as records, written back as-is. */
type Ticket = Record<string, unknown> & { kind?: unknown; code?: unknown; error?: unknown };

const str = (v: unknown): string => (typeof v === "string" ? v : "");
const hasCode = (t: Ticket): boolean => str(t.code).trim().length > 0;

/** True when a ticket is a slip that was MEANT to book: not an optional long
 *  shot and not held back by the method's `book_by_default`. Mirrors
 *  `bookingCodeCensus` in `apps/worker/src/captionCodes.ts` — the delivery alert
 *  and this tool must agree about which kinds are supposed to have a code. */
const eligible = (t: Ticket): boolean =>
  t.optionalLongShot !== true && !/book_?by_?default|optional long shot/i.test(str(t.error));

/** The kinds this artifact says are due a code and have none, with the reason the
 *  booking step recorded. Pure; never throws. */
export function missingCodeKinds(artifact: { tickets?: unknown }): MissingCode[] {
  const tickets: Ticket[] = Array.isArray(artifact.tickets)
    ? artifact.tickets.filter((t): t is Ticket => !!t && typeof t === "object")
    : [];
  const out: MissingCode[] = [];
  const seen = new Set<string>();
  for (const t of tickets) {
    const kind = str(t.kind);
    if (!kind || seen.has(kind)) continue;
    seen.add(kind);
    if (hasCode(t) || !eligible(t)) continue;
    out.push({ kind, reason: str(t.error) || "no code returned" });
  }
  return out;
}

/** Splice the freshly booked tickets into the day's artifact.
 *
 *  Invariants, in the order they matter:
 *   - a kind that already had a code keeps it, unchanged, unless it is one of
 *     `rebooked` (this tool never re-books a coded kind, so in practice the old
 *     code survives — `GU5252` on 2026-11-11);
 *   - ticket ORDER is the original artifact's, so the card and the caption read
 *     exactly as they did; a kind the old artifact did not list is appended;
 *   - `codes`, `legs`, `liveUnverified`, `code` and `error` are DERIVED from the
 *     merged ticket list, so no two fields can disagree;
 *   - `omissions` drops the re-coded kinds (they are no longer omitted) and keeps
 *     every other omission as written;
 *   - a `recodes` block records when, and why, this artifact was rewritten.
 *
 *  Pure. */
export function mergeRecodedArtifact(
  oldArtifact: Record<string, unknown>,
  freshArtifact: Record<string, unknown>,
  rebooked: readonly string[],
  reason: string,
  nowIso: string = new Date().toISOString()
): Record<string, unknown> {
  const asTickets = (v: unknown): Ticket[] =>
    Array.isArray(v) ? v.filter((t): t is Ticket => !!t && typeof t === "object") : [];
  const oldTickets = asTickets(oldArtifact.tickets);
  const freshTickets = asTickets(freshArtifact.tickets);
  const freshByKind = new Map<string, Ticket>();
  for (const t of freshTickets) {
    const k = str(t.kind);
    if (k) freshByKind.set(k, t);
  }
  const rebookedSet = new Set(rebooked.map((k) => str(k)));

  const merged: Ticket[] = [];
  const oldKinds = new Set(oldTickets.map((t) => str(t.kind)).filter(Boolean));
  for (const t of oldTickets) {
    const kind = str(t.kind);
    const fresh = kind ? freshByKind.get(kind) : undefined;
    if (fresh && rebookedSet.has(kind)) {
      merged.push(fresh);
      continue;
    }
    merged.push(t);
  }
  // A kind the day's artifact never listed is appended (order preserved); a kind it
  // DID list is never duplicated, and its existing ticket is never displaced by a
  // fresh one for a slip this run did not re-book.
  for (const t of freshTickets) {
    const kind = str(t.kind);
    if (kind && oldKinds.has(kind)) continue;
    merged.push(t);
  }

  const codes: Record<string, unknown> = {};
  const legs: unknown[] = [];
  const liveUnverified: unknown[] = [];
  for (const t of merged) {
    const kind = str(t.kind);
    if (hasCode(t) && kind) {
      codes[kind] = {
        code: t.code,
        loadUrl: t.loadUrl ?? null,
        legCount: t.legCount ?? null,
        totalOdds: t.totalOdds ?? null,
      };
    }
    if (Array.isArray(t.legs)) legs.push(...t.legs);
    if (Array.isArray(t.liveUnverified)) {
      for (const u of t.liveUnverified) liveUnverified.push({ slip: kind, ...(u as object) });
    }
  }
  const firstCode = merged.find((t) => hasCode(t))?.code ?? null;

  const oldOmissions = Array.isArray(oldArtifact.omissions)
    ? (oldArtifact.omissions as unknown[]).filter((o): o is string => typeof o === "string")
    : [];
  const omissions = oldOmissions.filter((o) => {
    const m = /^\s*([A-Z][A-Z0-9_]*)\s*:/.exec(o);
    return !m || !rebookedSet.has(m[1] ?? "");
  });
  const freshOmissions = Array.isArray(freshArtifact.omissions)
    ? (freshArtifact.omissions as unknown[]).filter((o): o is string => typeof o === "string")
    : [];

  const longShotsBooked = merged.some((t) => {
    const kind = str(t.kind);
    return hasCode(t) && /ACCA|FULL/.test(kind);
  });

  return {
    ...oldArtifact,
    date: oldArtifact.date ?? freshArtifact.date,
    mode: oldArtifact.mode ?? freshArtifact.mode ?? "directive",
    longShotsBooked,
    codes,
    tickets: merged,
    legs,
    liveUnverified,
    omissions: [...omissions, ...freshOmissions],
    code: firstCode,
    // The artifact's own badge: an error only when NOTHING carries a code.
    ...(firstCode
      ? { error: undefined }
      : { error: oldArtifact.error ?? freshArtifact.error ?? "no ticket returned a code" }),
    bookedAt: nowIso,
    recodes: {
      at: nowIso,
      reason,
      rebooked: [...rebookedSet],
      issued: merged.filter((t) => hasCode(t)).map((t) => str(t.kind)),
    },
  };
}

export interface RecodesOpts {
  /** Board date, `YYYY-MM-DD`. */
  date: string;
  /** Repo root (holds `.tmp/`). */
  root: string;
  /** `.tmp` override (replay directories); default `<root>/.tmp`. */
  tmpDir?: string;
  pythonBin?: string;
  /** Why the day is being re-coded. Stored in the artifact and, by the caller,
   *  in the delivery ledger. */
  reason: string;
  /** Skip the HTML re-render (artifact-only runs, tests). */
  skipRender?: boolean;
  /** [2026-11-11] Book and merge in memory, write NOTHING to disk. The recovery
   *  is usually run against the day's only booking artifact — a rehearsal must not
   *  be able to overwrite it, even with a merge that would have kept every code. */
  dryRun?: boolean;
  log?: (line: string) => void;
  /** Test seams. Production leaves every one undefined. */
  deps?: {
    loadDirectiveInputs?: typeof loadDirectiveInputs;
    bookDirectiveSlips?: typeof bookDirectiveSlips;
    renderTop39Html?: typeof renderTop39Html;
    loadBookingSafetyParams?: typeof loadBookingSafetyParams;
    /** The booking primitives, injected so a unit test never loads Playwright. */
    booking?: DirectiveBookingPrimitives;
    isBannedEventId?: DirectiveBookingDeps["isBannedEventId"];
    now?: () => Date;
  };
}

/** Just enough of `DirectiveBookingDeps` to type the seam without importing the
 *  booking runtime at module scope (that import would pull Playwright in). */
type DirectiveBookingPrimitives = Pick<
  DirectiveBookingDeps,
  "bookAccumulator" | "fetchEventData" | "mapMarket" | "resolveSelection"
>;

export interface RecodesResult {
  date: string;
  /** Kinds the artifact said were due a code and had none (the work list). */
  missing: MissingCode[];
  /** Kinds that carry a code AFTER the run, newly issued this run. */
  issued: string[];
  /** Kinds that still have no code, with the reason this run recorded. */
  stillMissing: MissingCode[];
  /** Where the merged artifact was written. */
  artifactPath: string;
  render: RenderTop39Result | null;
  /** The day's caption as the JSON artifact carries it (pre-code-merge). */
  caption: string | null;
  /** True when this run produced a re-coded artifact — i.e. the merge added at
   *  least one code or a fresh reason. On a `dryRun` the artifact is NOT written,
   *  but the answer is still true because the run found work worth doing. */
  changed: boolean;
  log: string[];
}

/** Re-code a delivered day. Never throws on a booking failure: a slip that still
 *  cannot book comes back in `stillMissing` with its reason, and the artifact on
 *  disk keeps every code that already existed. */
export async function recodesDay(opts: RecodesOpts): Promise<RecodesResult> {
  const lines: string[] = [];
  const log = (line: string): void => {
    lines.push(line.trimEnd());
    (opts.log ?? ((l: string) => process.stdout.write(`${l}\n`)))(line.trimEnd());
  };
  const tmpDir = opts.tmpDir ?? join(opts.root, ".tmp");
  const bookingPath = join(tmpDir, `booking_${opts.date}.json`);
  const boardPath = join(tmpDir, `top39_final_${opts.date}.json`);
  const nowIso = (opts.deps?.now?.() ?? new Date()).toISOString();

  if (!existsSync(bookingPath)) {
    throw new Error(`no booking artifact at ${bookingPath} — nothing to re-code`);
  }
  const oldArtifact = JSON.parse(readFileSync(bookingPath, "utf8")) as Record<string, unknown>;
  const missing = missingCodeKinds(oldArtifact);
  log(
    `[recodes] ${opts.date}: ${missing.length} slip(s) due a code` +
      (missing.length ? ` — ${missing.map((m) => m.kind).join(", ")}` : "")
  );

  let boardCaption: string | null = null;
  if (existsSync(boardPath)) {
    try {
      const board = JSON.parse(readFileSync(boardPath, "utf8")) as {
        delivery?: { caption?: unknown };
        engineMeta?: unknown;
      };
      boardCaption = typeof board.delivery?.caption === "string" ? board.delivery.caption : null;
      // [2026-11-11] The day's own booking artifact is the authority on whether
      // this was a directive run (`mode: "directive"`); the board's engineMeta is
      // the fallback (an older artifact without `mode`).
      const directive = oldArtifact.mode === "directive" || isDirectiveEngineMeta(board.engineMeta);
      if (missing.length > 0 && !directive) {
        throw new Error(
          `${boardPath} is not a directive-engine board — --recodes only re-books method slips`
        );
      }
    } catch (err) {
      if (err instanceof Error && /not a directive-engine board/.test(err.message)) throw err;
      boardCaption = null;
    }
  }

  if (missing.length === 0) {
    log("[recodes] every eligible slip already has a code — nothing to re-book");
    return {
      date: opts.date,
      missing,
      issued: [],
      stillMissing: [],
      artifactPath: bookingPath,
      render: null,
      caption: boardCaption,
      changed: false,
      log: lines,
    };
  }

  const loadInputs = opts.deps?.loadDirectiveInputs ?? loadDirectiveInputs;
  const inputs = loadInputs(tmpDir, opts.date);
  if (!inputs) {
    throw new Error(
      `method file for ${opts.date} is not on disk (${tmpDir}) — cannot re-book; re-run the engine instead`
    );
  }
  const boardEngineId = (() => {
    try {
      const board = JSON.parse(readFileSync(boardPath, "utf8")) as {
        engineMeta?: { engineId?: unknown };
      };
      return typeof board.engineMeta?.engineId === "string" ? board.engineMeta.engineId : null;
    } catch {
      return null;
    }
  })();

  const booking: DirectiveBookingPrimitives =
    opts.deps?.booking ??
    (await import("@oracle/booking").then(
      (m): DirectiveBookingPrimitives => ({
        bookAccumulator: m.bookAccumulator,
        fetchEventData: m.fetchEventData,
        mapMarket: m.mapMarket,
        resolveSelection: m.resolveSelection,
      })
    ));
  const banned = opts.deps?.isBannedEventId ?? (await import("./index.js")).isBannedEventId;

  const book = opts.deps?.bookDirectiveSlips ?? bookDirectiveSlips;
  const outcome: DirectiveBookingOutcome = await book({
    method: inputs.method,
    verify: inputs.verify,
    params: (opts.deps?.loadBookingSafetyParams ?? loadBookingSafetyParams)(),
    deps: { ...booking, isBannedEventId: banned },
    onlyKinds: missing.map((m) => m.kind),
    ...(boardEngineId === "hfpts" ? { allowUnder: true } : {}),
  });

  for (const t of outcome.tickets) {
    log(
      `[recodes] SLIP-BOOKED ${t.kind} ${t.label}: code=${t.code ?? "none"} booked=${t.booked} ` +
        `unmatched=${t.unmatched} safetyDrops=${t.safetyDrops?.length ?? 0}`
    );
    if (t.error) log(`[recodes] ${t.kind} reason: ${t.error}`);
  }

  const freshArtifact = directiveBookingArtifact(
    opts.date,
    outcome,
    (inputs.method.METHOD_VERSION as string | undefined) ?? null
  );
  const merged = mergeRecodedArtifact(
    oldArtifact,
    freshArtifact,
    missing.map((m) => m.kind),
    opts.reason,
    nowIso
  );
  if (opts.dryRun === true) {
    // Rehearsal: the merge is computed (so `issued`/`stillMissing` are the truth)
    // but the day's only booking artifact is left exactly as it was.
    log(`[recodes] dry run — artifact NOT rewritten (${bookingPath})`);
  } else {
    mkdirSync(tmpDir, { recursive: true });
    writeFileSync(bookingPath, JSON.stringify(merged, null, 2));
    log(`[recodes] artifact rewritten: ${bookingPath}`);
  }

  const issued = missing
    .map((m) => m.kind)
    .filter((kind) => {
      const t = (merged.tickets as Ticket[]).find((x) => str(x.kind) === kind);
      return !!t && hasCode(t);
    });
  const stillMissing = missingCodeKinds(merged);

  const render = opts.skipRender
    ? null
    : await (opts.deps?.renderTop39Html ?? renderTop39Html)({
        date: opts.date,
        jsonPath: boardPath,
        root: opts.root,
        tmpDir,
        ...(opts.pythonBin ? { pythonBin: opts.pythonBin } : {}),
        log: (l: string) => log(l),
      });
  if (render?.error) log(`[recodes] render failed: ${render.error}`);

  return {
    date: opts.date,
    missing,
    issued,
    stillMissing,
    artifactPath: bookingPath,
    render,
    caption: boardCaption,
    changed: true,
    log: lines,
  };
}
