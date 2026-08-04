/** Cline CLI agent helper — the owner's requested model chain (issue #8):
 *  deepseek/deepseek-v4-flash primary → cline-free/glm-5.2 →
 *  poolside/laguna-s-2.1:free → stepfun/step-3.7-flash fallback, with Claude
 *  as the last-resort fallback. Replaces the direct Claude/Sonnet invocations
 *  in the ORACLE pipeline where the owner asked for Cline.
 *
 *  Pure subprocess wrapper: shells out to the `cline` CLI when available.
 *  Fails open — when `cline` isn't on PATH, callers degrade to their existing
 *  deterministic path (never a hard failure). */
import { execFile } from "node:child_process";
import { promisify } from "node:util";

const execFileAsync = promisify(execFile);

/** The Cline model chain — primary first, fallbacks in order. */
export const CLINE_MODEL_CHAIN = [
  "deepseek/deepseek-v4-flash",
  "cline-free/glm-5.2",
  "poolside/laguna-s-2.1:free",
  "stepfun/step-3.7-flash",
] as const;

/** Whether the `cline` CLI is available on PATH. Cached after first check. */
let clineAvailable: boolean | null = null;
export async function isClineAvailable(): Promise<boolean> {
  if (clineAvailable !== null) return clineAvailable;
  try {
    await execFileAsync("cline", ["--version"], { timeout: 5000 });
    clineAvailable = true;
  } catch {
    clineAvailable = false;
  }
  return clineAvailable;
}

/** Run one Cline CLI agent with a prompt, cycling the model chain until one
 *  succeeds (quota fallback). Returns the raw stdout text, or null when every
 *  model in the chain failed. Fails open — never throws. */
export async function runClineAgent(prompt: string): Promise<string | null> {
  if (!(await isClineAvailable())) return null;
  for (const model of CLINE_MODEL_CHAIN) {
    try {
      const { stdout } = await execFileAsync("cline", ["-p", prompt, "--model", model], {
        timeout: 120_000,
        maxBuffer: 10 * 1024 * 1024,
      });
      if (stdout && stdout.trim().length > 0) return stdout.trim();
    } catch {
      // try next model in the chain
    }
  }
  return null;
}
