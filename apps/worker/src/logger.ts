/** [Audit 2026] Structured logger — deferred item #6, now implemented.
 *
 *  Constraint that kept this deferred: the worker's ~158 process.stdout/stderr
 *  write sites are load-bearing — log-scraping tooling greps the exact
 *  `[tag] message` prefixes. So this logger's DEFAULT (text) mode is a byte-
 *  identical passthrough: same stream, same prefix, single trailing newline.
 *  Nothing changes for existing consumers until ORACLE_LOG_JSON=1 is set.
 *
 *  JSON mode (ORACLE_LOG_JSON=1) emits one JSON object per line:
 *    {"ts":"2026-08-22T10:00:00.000Z","level":"info","tag":"batch","msg":"..."}
 *  The `[tag]` is parsed OUT of the message so downstream JSON consumers get a
 *  structured field instead of a string to re-parse. Lines without a leading
 *  `[tag]` keep the whole text as msg with tag=null.
 *
 *  Migration path for the remaining ~156 call sites: replace
 *    process.stdout.write(`[tag] ...\n`)  →  logInfo(`[tag] ...`)
 *    process.stderr.write(`[tag] ...`)    →  logWarn(`[tag] ...`)
 *  (trailing-newline handling is the logger's job). workerUtils.ts is migrated
 *  as the reference adoption; the rest follow module-by-module with no
 *  behavioral change in text mode.
 */

export type LogLevel = "info" | "warn";

const JSON_MODE = process.env.ORACLE_LOG_JSON === "1";

/** Parse a leading "[tag]" off a log line. Returns [tag|null, rest]. */
export function splitTag(line: string): [string | null, string] {
  const m = /^\[([^\]]+)\]\s?/.exec(line);
  return m ? [m[1]!, line.slice(m[0]!.length)] : [null, line];
}

function emit(level: LogLevel, stream: NodeJS.WriteStream, line: string): void {
  const text = line.endsWith("\n") ? line : `${line}\n`;
  if (!JSON_MODE) {
    // Text mode: byte-identical to the pre-logger convention.
    stream.write(text);
    return;
  }
  const [tag, msg] = splitTag(text.replace(/\n$/, ""));
  stream.write(
    `${JSON.stringify({ ts: new Date().toISOString(), level, tag, msg })}
`
  );
}

/** Informational line → stdout. Prefix-preserving in text mode. */
export function logInfo(line: string): void {
  emit("info", process.stdout, line);
}

/** Warning/diagnostic line → stderr. Prefix-preserving in text mode. */
export function logWarn(line: string): void {
  emit("warn", process.stderr, line);
}
