/** P0-1 (audit 2026-08) — concrete typed error class implementing the PRD §11A
 *  AgentError contract that types.ts declares as a plain interface. Provider and
 *  pipeline boundaries throw OracleError so operators can branch programmatically
 *  on `code`/`retriable`; catch sites funnel unknown throws through toAgentError()
 *  so RunManifest outcomes always carry a typed code.
 *
 *  Contract rules:
 *  - Message text is unchanged from the prose it replaces (log-grep compatibility).
 *  - `code` comes from AgentErrorCode; `retriable` says whether a retry with backoff
 *    can plausibly succeed (quota/rate limits yes, bad keys no).
 *  - Never construct bare `new Error(...)` at a provider boundary again — wrap here. */

import type { AgentError, AgentErrorCode } from "./types.js";

export class OracleError extends Error {
  readonly code: AgentErrorCode;
  readonly retriable: boolean;
  readonly fixtureId?: string;
  readonly detail?: unknown;

  constructor(
    code: AgentErrorCode,
    message: string,
    opts: { retriable?: boolean; fixtureId?: string; detail?: unknown; cause?: unknown } = {}
  ) {
    super(message);
    this.name = "OracleError";
    this.code = code;
    this.retriable = opts.retriable ?? false;
    if (opts.fixtureId !== undefined) this.fixtureId = opts.fixtureId;
    if (opts.detail !== undefined) this.detail = opts.detail;
    if (opts.cause !== undefined) this.cause = opts.cause;
  }

  /** Project onto the plain AgentError shape RunManifest/FixtureOutcome consume. */
  toAgentError(): AgentError {
    return {
      code: this.code,
      message: this.message,
      retriable: this.retriable,
      ...(this.fixtureId !== undefined ? { fixtureId: this.fixtureId } : {}),
      ...(this.detail !== undefined ? { detail: this.detail } : {}),
    };
  }
}

/** Catch-site mapper: normalise any thrown value into the typed AgentError shape.
 *  OracleErrors pass through their own code/retriability; everything else becomes
 *  { code: "INTERNAL", retriable: false } with the original message preserved. */
export function toAgentError(err: unknown, fixtureId?: string): AgentError {
  if (err instanceof OracleError) {
    const base = err.toAgentError();
    return fixtureId !== undefined && base.fixtureId === undefined ? { ...base, fixtureId } : base;
  }
  return {
    code: "INTERNAL",
    message: err instanceof Error ? err.message : String(err),
    retriable: false,
    ...(fixtureId !== undefined ? { fixtureId } : {}),
  };
}
