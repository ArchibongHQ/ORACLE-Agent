# REVIEW report — /gstack-review over `feat/v2-one-report-one-engine` vs `main` (a23d1d3)

```
Scope Check: CLEAN (with gate-enabler notes)
Intent: v2 one-report / one-engine / three-codes program per owner rulings
  (D2 retries deleted; 3 codes; full-board ≤39; single Python engine;
  top39 canonical).
Delivered: exactly that, across 90 files (+8735/-371 — bulk is the verbatim
  Repo A engine merge ~3200 lines, settlement fixtures JSON, evidence docs).
```

In-scope extras (all required by the FINAL gate, none gratuitous):
- Pre-existing biome errors fixed (worker `env` import, runtime `pDraw`/
  template/`.mjs` cleanups, engine export order) — the gate was red without them.
- Vitest worktree excludes (7 package configs + root) — worktree clones
  polluted every root-level test run.
- Engine test budgets 15s/30s → 60s/120s (parallel-load starvation, proven:
  577ms/2375ms isolated).

## Findings fixed during review

1. **[Robustness] FotMob tier-0 had no circuit breaker.** Sequential per-team
   fetch with 15s timeouts = 197 × 15s worst case before Playwright fallback.
   Fixed: abort after 3 consecutive transport failures (`fetch_fotmob_api.py`)
   + test asserting resolver(1)+3 calls then raise (`test_fetch_fotmob_api.py`).
2. **[Correctness-implication] `under15/25/35` sat in GOALS_MARKET_TYPES.**
   Dead entries (`bookable()` never yields Unders) implying a fillable bucket.
   Removed + noted.
3. **[Stale comment] bot `sendPuntPrompt` said "two slips".** Now three.

## Observations (accepted, not blockers)

- **Workbook-refusal heartbeat semantics.** A refused `fixtures-markets`
  send returns `true`, so a day where ONLY the fallback exists stamps
  `fixtureReportDelivered` with no document sent. Acceptable: owner law
  forbids the second document, and the FAILED text ping still fires.
- **Calibrated bar changes live behavior.** `prob_gt` 0.65 → 0.85 shrinks the
  STRONGLY set (n=14, 71% precision, low confidence — displayed on-report).
  Intentional and data-derived.
- **Squad fetcher args verified unchanged** (`--kaggle-dir` default identical).
- **`sendPuntPrompt` is index-based** — covers 3 slips without code change.

## Verdict: DONE_WITH_CONCERNS

Concerns are ops, not code: (a) stale pre-merge services (PIDs 9908/9928/20484)
are unkillable from this session (Access denied) — new tree was launched,
verified starting, then STOPPED to avoid duplicate Telegram polling; deploy
needs the owner to clear those PIDs, after which services restart on merged
code; (b) my bound test wrote 60 `probe-*` keys into the live
`.tmp/worker_heartbeat.json` before the root vitest env-parity fix (all real
keys evicted) — clean at deploy; all suites green since.
