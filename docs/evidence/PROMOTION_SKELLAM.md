# Promotion proof — `useSkellam=true`

Live since `16a8fc3` (2026-10-01, owner override). Previously `false`.

## Hypothesis
Using the Skellam cross-check for the Asian-handicap / supremacy path instead
of a matrix-only baseline produces stabler handicap pricing — falsified if
handicap-family RPS or CLV is no better than the baseline it replaced.

## Scope, stated precisely
`skellamAHCover` is a **diagnostic** field in the live path: the 20% §8.2b
blend reads `skProbs.{home,draw,away}`, not the cover value
(`packages/engine/src/execution/index.ts:1832-1854`). The flip therefore
changes what is computed and reported, not which number is staked. That is why
the risk here is low and the evidence bar is correspondingly modest.

## Resolved documentation defect
The docstring previously claimed `line = -0.5 → P(home wins)` while the
predicate `k > line` admits `k = 0`, i.e. the true quantity is
`P(home wins OR draws)`. Fixed in `218c9c4`; the **predicate was correct and
was not changed**, and `skellamShadow.test.ts` now pins the decomposition
(`cover(-0.5) = P(home) + P(draw)`, `cover(0) = P(home)`), independently
cross-checked by `golden.test.ts`.

## Primary metric
**RPS** on the handicap family; CLV confirming.

## Acceptance rule
`n >= 300 resolved handicap picks AND |ΔRPS| >= 0.002 AND CI_upper < 0`.

## Current data status
- Handicap picks: 0 resolved with the flag on.
- Related and *not* to be conflated with this proof: Asian handicap only
  became settleable at all in Phase 2 (the `hcpLine` threading). Until that
  landed, handicap results could not enter the ledger — so there is no
  historical handicap baseline to beat, which is itself the reason this
  family's proof will take longest.

## Verdict
**PENDING — insufficient data.**

## Rollback
`ORACLE_USE_SKELLAM=off`, or an explicit `useSkellam: false`.