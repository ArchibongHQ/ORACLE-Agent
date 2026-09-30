# SKILLS INVENTORY (v2 Phase 9 — verified 2026-09-30)

`.claude/skills/` contains exactly **12** directories. Eleven carry a
`SKILL.md` (one-line purpose from its front-matter `description`); `review/`
is checklist-based (no SKILL.md — `checklist.md`, `design-checklist.md`,
`greptile-triage.md` + `specialists/`).

| # | Directory | Purpose |
|---|---|---|
| 1 | `build-until-green` | Fix until typecheck and production build both succeed |
| 2 | `coverage-until-threshold` | Add tests until coverage target is met without changing production behavior |
| 3 | `de-sloppify-pass` | Cleanup pass — removes debug code, dead branches, and poor naming after implementation |
| 4 | `independent-verifier-pass` | Separate verification pass with no implementer context — trusts only command output |
| 5 | `oracle-bet-candidates` | Generate and deliver ORACLE's daily Top-39 value-picks report |
| 6 | `oracle-engine` | Navigate ORACLE's deterministic prediction engine — module map, math quick-ref |
| 7 | `orchestrator` | Turns objectives into coordinated multi-agent loops |
| 8 | `review` | Checklist-based review (no SKILL.md): checklist, design-checklist, greptile-triage, specialists |
| 9 | `ship-pr-until-green` | Implement + Test + PR + Fix CI until merge-ready |
| 10 | `sportybet-stats-probe` | Discover/verify new SportyBet-Sportradar gismo stats endpoints, then wire them |
| 11 | `test-until-green` | Run tests and fix until the entire suite passes |
| 12 | `webperf` | Live Core Web Vitals / web performance audit against apps/web |

Machine-level skills: [not inspectable from this repo].
