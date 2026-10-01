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

Post-merge file hashes (sha256, first 16). `test_manifest.py` fails CI if
any file changes without this manifest being updated — that is the
anti-drift lock within this repo:

- hygiene:  377ea7a3d6c35446
- markets:  1803dadee593e72a
- model:    a343b19c02ceb68e   # 2026-10-01: rho_for_league + Grid rho (Phase 1.5)
- run:      cbff16cd2414acd3

Changelog (post-merge edits; hashes above always reflect current files):
- 2026-10-01: overall_score on ledger rows (audit-6); EV-primary crown behind
  ORACLE_CROWN_OBJECTIVE + band/gain scales + AH title (Phase 1.1-1.4); rho
  stamp + shippable predicate/filter (Phase 1.5/1.7); drawValue shadow +
  draw_regime() generalization (Phase 4.1/4.4).
- selftest: 99cbf85fd210b420
- signals:  016b5eede7b6f327
