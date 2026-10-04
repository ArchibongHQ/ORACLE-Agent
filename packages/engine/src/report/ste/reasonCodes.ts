/**
 * Reason codes: the shape the engine hands the renderer instead of prose.
 *
 * A field that used to carry a built string carries a code plus its parameters
 * from now on. The renderer asks for the code and the phrasebook turns it into a
 * sentence. The old strings stay on the object, because the veto census and the
 * logs read them and neither is reader-facing, so nothing downstream breaks and
 * no board number moves.
 *
 * Every field added here is optional and additive. A row produced by an older
 * engine build still renders, because the renderer falls back to the legacy
 * string when a code is absent.
 */

/** One code and the parameters that fill its slots. */
export type ReasonCode = {
  /** A key in phrasebook.json. */
  code: string;
  /** Slot values, already numbers where the format expects a number. */
  params: Record<string, string | number>;
};

/**
 * Narrowing guard for values arriving from JSON, a worker artifact or a replay
 * board. A malformed code must not reach the phrasebook, which throws on an
 * unknown code by design.
 */
export function isReasonCode(value: unknown): value is ReasonCode {
  if (!value || typeof value !== "object") return false;
  const candidate = value as { code?: unknown; params?: unknown };
  if (typeof candidate.code !== "string" || candidate.code === "") return false;
  if (candidate.params === undefined) return true;
  return (
    !!candidate.params && typeof candidate.params === "object" && !Array.isArray(candidate.params)
  );
}

/**
 * The codes a row carries, or an empty list.
 *
 * Reading this is defensive on purpose: the artifact is a file on disk that a
 * worker wrote earlier, so a code can be absent, null, or malformed without the
 * report failing to render.
 */
export function codesOf(value: unknown): ReasonCode[] {
  if (!Array.isArray(value)) return [];
  return value.filter(isReasonCode);
}

/** One code, or null. The single-code sibling of {@link codesOf}. */
export function codeOf(value: unknown): ReasonCode | null {
  return isReasonCode(value) ? value : null;
}
