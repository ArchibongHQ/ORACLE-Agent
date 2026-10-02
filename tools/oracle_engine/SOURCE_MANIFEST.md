# `tools/oracle_engine/` source manifest (audit F-E drift guard)

Merged 2026-09-30 from Repo A (`C:\Users\HP PC\Documents\ORACLE\scripts/`,
separate git repo, HEAD `v4.3 conditioned DC12`). Repo A copies are
**untouched** — retirement there is owner scope (§7 D3), not this repo.

Adaptations applied at merge (mechanical, behavior-preserving):
- sibling imports → relative package imports (relative-first, absolute
  fallback for standalone use);
- `ROOT`: `parents[1]` → `parents[2]` (= repo root), `OUT_DIR` =
  `.tmp/oracle_engine/` (was `scripts/`);
- `SIDECAR`: dropped the `"ORACLE Agent"` segment (Repo A-ism);
- usage docstring → `python -m tools.oracle_engine.oracle_indep_run`;
- 2026-10-01: `sys.path` fallback kept; absolute imports converted (F-C).

Post-merge file hashes (sha256 over LF-normalized content, first 16 —
normalized so Windows CRLF and Linux LF checkouts agree; enforced by
`test_manifest.py`, which fails CI if any file changes without this
manifest being updated):

- hygiene:  8cf024f40780997b
- markets:  843c99eda2d5c7fb
- model:    5787baaa4a570e39
- run:      62ac2e8f1d402bde
- selftest: 626724d63e187690
- signals:  ca27b14f3f4dc659
- golden:   446befccf09884c4

Changelog (post-merge edits reflected above):
- 2026-10-02 (overhaul P0/G1): `--sidecar <path>` (frozen capture, .gz-aware)
  + `--now <iso>` on `oracle_indep_run`, so the engine replays the committed
  2026-10-02 golden deterministically; new `golden.py` loader mirrors
  `packages/runtime/src/goldenReplay.ts` (same path/date/clock constants).
- 2026-10-01 (flip-on): crown default support→ev (explicit support rollback);
  ORACLE_DRAW_VALUE tri-state (default on) with Draw selection wiring in
  _gate_notes + drawValueMode on the digest/fixtureDigest; drawValue computed
  once per fixture and reused.
- 2026-10-01: overall_score on ledger rows (audit-6); EV-primary crown behind
  ORACLE_CROWN_OBJECTIVE + band/gain scales + AH title (Phase 1.1-1.4); rho
  stamp + shippable predicate/filter (Phase 1.5/1.7); drawValue shadow +
  draw_regime() generalization (Phase 4.1/4.4); per-league rho plumbing.
