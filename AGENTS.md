# AGENTS.md — agent instruction index (v2 Phase 9)

This repo uses `.md` files for agent instructions. Do not convert `.md` to
any other extension — every reference in `CLAUDE.md`, `docs/`, and
`workflows/` would break.

## Routing (mirrors CLAUDE.md, rules live there — not duplicated here)

- [`.claude/rules/gstack-integration.md`](.claude/rules/gstack-integration.md) — gstack stage-to-command table + skill routing rules
- [`.claude/rules/verification.md`](.claude/rules/verification.md) — mandatory post-change verification loop
- [`.claude/rules/typescript.md`](.claude/rules/typescript.md) — TypeScript conventions
- [`.claude/rules/git-workflow.md`](.claude/rules/git-workflow.md) — branching, commit style, PR review checklist, deployment stages

## Skills

12 repo skills — see [`docs/SKILLS_INVENTORY.md`](docs/SKILLS_INVENTORY.md)
for the full table (11 `SKILL.md` + checklist-based `review/`).

## Pipeline (v2 delivery/booking/engine)

- [`docs/PIPELINE_MAP.md`](docs/PIPELINE_MAP.md) — two-repo topology, canonical document (D1), size numbers, **board + booking invariants (§3b: 39 is a maximum not a quota, exactly 4 booking codes, de-vig partner rule)**, cron table
- [`docs/ENGINE_ROLES.md`](docs/ENGINE_ROLES.md) — the single-engine model: shared probability core (`packages/engine/src/core/` ⇄ `tools/oracle_engine/core.py`) + the de-vig rules, audit veto, live TS pricer
- [`docs/PROMOTION_CHECKLIST.md`](docs/PROMOTION_CHECKLIST.md) — how engine changes land
- [`HANDOFF.md`](HANDOFF.md) — the single live tracker (evidence per phase)
