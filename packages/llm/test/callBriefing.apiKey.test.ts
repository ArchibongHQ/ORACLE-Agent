/** callBriefing bad-key fail-fast (2026-10-24 defect).
 *
 *  An invalid GEMINI_API_KEY returns HTTP 400 `API_KEY_INVALID`, which the
 *  briefing tier used to pay once per fixture × temperature — roughly five hours
 *  of a slate — because each failure looked like an ordinary per-call rejection
 *  and the cascade simply moved on. `isApiKeyInvalidMessage` is the pure matcher
 *  that latches the tier off after the first proven-bad key; this file pins its
 *  vocabulary in both directions, so a transient 429/503/timeout can never take
 *  the tier down for the rest of the run. */
import { describe, expect, it } from "vitest";
import { isApiKeyInvalidMessage } from "../src/callBriefing.js";

describe("callBriefing — bad-key fail-fast", () => {
  it("recognises the 400 API_KEY_INVALID shapes Google actually returns", () => {
    expect(
      isApiKeyInvalidMessage(
        "[GoogleGenerativeAI Error]: Error fetching from https://generativelanguage.googleapis.com: API key not valid. Please pass a valid API key."
      )
    ).toBe(true);
    expect(
      isApiKeyInvalidMessage(
        '400 {"error":{"code":400,"message":"API key not valid. Please pass a valid API key.","status":"API_KEY_INVALID"}}'
      )
    ).toBe(true);
    expect(isApiKeyInvalidMessage("INVALID_API_KEY")).toBe(true);
    expect(isApiKeyInvalidMessage("invalid api key")).toBe(true);
  });

  it("never latches on a transient or unrelated failure", () => {
    expect(isApiKeyInvalidMessage("429 RESOURCE_EXHAUSTED: quota exceeded")).toBe(false);
    expect(isApiKeyInvalidMessage("503 UNAVAILABLE: model overloaded")).toBe(false);
    expect(isApiKeyInvalidMessage("The operation was aborted due to timeout")).toBe(false);
    expect(isApiKeyInvalidMessage("Gemini briefing ensemble: all calls failed")).toBe(false);
    expect(isApiKeyInvalidMessage("")).toBe(false);
  });
});
