/** [C7] Independent-audit worker slot — runs the Python audit + renderer after
 *  the morning board lands, ~09:45 WAT.
 *
 *  Tri-state ORACLE_AUDIT (default shadow, unrecognised ⇒ safe shadow):
 *    off    — the audit does not run at all (no artifact, no log beyond one line).
 *    shadow — audit_run.py + render_audit_html.py run; artifacts land in
 *             .tmp/audit/; nothing is delivered and nothing gates the board.
 *    on     — today identical to shadow; reserved as the seat any future
 *             audit-gated delivery would live behind.
 *
 *  Fail-open throughout: a missing sidecar, a Python crash, a timeout, or a
 *  missing renderer all log one line and return — the board already shipped
 *  and the audit must never break it. Pure-ish: parseAuditMode is exported
 *  for tests; runIndependentAudit performs the I/O.
 */
import { PYTHON_BIN, ROOT } from "./workerContext.js";
import { runPythonScript } from "./workerUtils.js";

export type AuditMode = "off" | "shadow" | "on";

export const AUDIT_ENV = "ORACLE_AUDIT";

export function parseAuditMode(raw: string | undefined): AuditMode {
  const v = (raw ?? "").trim().toLowerCase();
  if (v === "off" || v === "on" || v === "shadow") return v;
  return "shadow";
}

export function resolveAuditMode(): AuditMode {
  return parseAuditMode(process.env[AUDIT_ENV]);
}

/** Run the audit + renderer for `date`. Returns the artifact names written
 *  (empty on skip/failure). Never throws — every failure is one log line. */
export async function runIndependentAudit(date: string): Promise<string[]> {
  const mode = resolveAuditMode();
  if (mode === "off") {
    process.stdout.write("[audit] ORACLE_AUDIT=off — independent audit skipped\n");
    return [];
  }
  const written: string[] = [];
  try {
    const run = await runPythonScript(PYTHON_BIN, "tools/oracle_audit/audit_run.py", [date], {
      cwd: ROOT,
    });
    if (run.err) {
      process.stderr.write(
        `[audit] audit_run.py failed (fail-open, board unaffected): ${String(run.err.message ?? run.err).slice(0, 300)}\n`
      );
      return [];
    }
    const render = await runPythonScript(
      PYTHON_BIN,
      "tools/oracle_audit/render_audit_html.py",
      [date],
      { cwd: ROOT }
    );
    if (render.err) {
      process.stderr.write(
        `[audit] render_audit_html.py failed (fail-open, JSON artifacts kept): ${String(render.err.message ?? render.err).slice(0, 300)}\n`
      );
    }
    for (const line of `${run.stdout ?? ""}\n${render.stdout ?? ""}`.split("\n")) {
      const m = /^wrote (.+)$/.exec(line.trim());
      if (m) written.push(m[1] as string);
    }
    process.stdout.write(
      `[audit] independent audit (${mode}) done — ${written.length} artifact(s)\n`
    );
  } catch (err) {
    process.stderr.write(
      `[audit] slot failed (fail-open, board unaffected): ${err instanceof Error ? err.message : String(err)}\n`
    );
  }
  return written;
}
