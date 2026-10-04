# penaltyblog evaluation (P1 requirement, plan line ~240 / §4.6)

Date: 2026-10-04 | Branch: feature/engine-p1-followup | Compared against: `tools/oracle_engine/core.py` (plan §4.1 `devig.py` + `grid.py` rows)

## DECISION: REJECT as a runtime dependency; ADOPT-FOR-TEST-ORACLE-ONLY

Do not add penaltyblog to the engine's runtime. Optionally use it (in a throwaway venv, never in `pyproject`/lockfile) as an independent cross-check of `devig_power` / `devig_shin`.

Why, in order of weight:
1. **No capability gap.** Power de-vig in core.py equals penaltyblog's to 8e-10 pp. The Dixon-Coles grid is ~40 lines in core.py, already golden-tested. Nothing to gain.
2. **Its DC grid helper disagrees with the Dixon-Coles 1997 formula.** `create_dixon_coles_grid` swaps the two off-diagonal low-score cells vs the paper AND vs penaltyblog's own fitted model (details below). Differences up to 1.27 pp on 1X2 at identical λ/ρ. Adopting it would move probabilities the wrong way.
3. **Weight.** Hard deps include pandas, scipy, matplotlib, plotly, kaleido, lxml, statsbombpy, a TLS-fingerprint HTTP client, pulp. Isolated venv: 576 MB (with pip-audit + shin added); `import penaltyblog` = 5.7 s because the package eagerly imports everything. We use ~3 functions.
4. **Licence and security were fine** (MIT; pip-audit clean for penaltyblog and its deps), so those are not the blockers.

Plain-English glosses: *de-vig* = strip the bookmaker's margin from odds to get fair probabilities. *Power / Shin* = two margin-stripping recipes (Shin models insider betting; power shrinks every price by the same exponent). *Dixon-Coles (DC)* = independent Poisson goals plus a fix-up factor (tau, ρ) on 0-0, 1-0, 0-1, 1-1. *Grid* = table of P(home goals, away goals). *AH* = Asian handicap. *pp* = percentage points.

## Evidence table

| Item | Finding | Source / how verified |
|---|---|---|
| Version / date | 1.13.0, uploaded 2026-10-01 (42 releases; 1.12.0 2026-08-21, 1.11.0 2026-06-02, 1.10.0 2026-05-20) | PyPI JSON API (curl, parsed) |
| Plan staleness | Plan cites v1.10 (May 2026); current is 1.13.0, still 1.x | PyPI JSON |
| Licence | MIT, "Copyright 2021 Martin Eastwood" (repo file is `LICENCE`). PyPI `license` field is empty; no licence classifier, so the repo file is the authority. GitHub API reports `mit` | raw.githubusercontent LICENCE + GitHub API |
| Compatibility | MIT is compatible with our usage (no copyleft). Would need MIT notice in any vendored copy | - |
| Maintenance | Last push 2026-10-01; 844 commits; 229 stars, 32 forks; 1 open issue (#49 "Hi Martin", 2026-09-30, not substantive). Single maintainer (bus-factor 1) | GitHub API |
| Python / wheels | >=3.10; Cython wheels for cp310-cp315 incl. `win_amd64`; installed cleanly on Windows 11 / Python 3.13.13, no compiler needed | PyPI file list + actual install |
| Dependencies | 22 hard: numpy, scipy, pandas, matplotlib, plotly, kaleido, lxml, bs4, html5lib, cssselect, networkx, pulp, statsbombpy, requests, fsspec, ipywidgets, orjson, tqdm, tabulate, cython, socks, wrapper-tls-requests | PyPI `requires_dist`, `pip show` |
| Features | Poisson, Dixon-Coles, Bivariate Poisson, Zero-inflated Poisson, Negative Binomial, Weibull copula, Bayesian/hierarchical models; `FootballProbabilityGrid` with 1X2, DC, DNB, BTTS, totals, AH incl. quarter lines; de-vig methods: multiplicative, additive, power, Shin, odds-ratio, differential-margin-weighting, logarithmic; Elo/Massey/Colley/Pi ratings; scrapers | installed package introspection; [docs](https://penaltyblog.readthedocs.io/en/latest/implied/implied.html); [repo](https://github.com/martineastwood/penaltyblog) |
| Security scan | `pip-audit` 2.10.1 on the venv: 8 advisory rows, ALL on `pip 26.0.1` itself (PYSEC-2026-2875, -2876, -196, -3721; fixed in pip 26.1 to 26.2). **Zero** on penaltyblog or any dependency | `python -m pip_audit` |
| Known issues | No open bug reports. Our own finding: grid-helper tau cell swap (below) | experiment |

## Parity experiment (isolated venv in OS temp; repo env untouched; core.py imported read-only)

Inputs: all 30 fixtures in `docs/evidence/golden/2026-10-02/parity_cases.json` (the brief asked for 5-10; 30 was cheap). Same λ and ρ fed to both sides, so differences are model/recipe, not inputs.

| Comparison | n | max abs diff | mean abs diff |
|---|---|---|---|
| Power de-vig, all 12 market types (2- and 3-way, incl. DC trio) | 360 | 0.0000 pp (8e-10) | 0.0000 pp |
| Shin de-vig vs core `devig_shin`, 1X2 | 30 | **1.69 pp** | **0.55 pp** |
| Shin de-vig: penaltyblog vs independent `shin` pkg (mberk) | 30 | 0.0000 pp | 0.0000 pp |
| DC grid, penaltyblog helper vs core, 1X2/O-U 1.5,2.5,3.5/BTTS/DNB/AH 0 and -0.5/-1.0 | 210 | 1.27 pp | 0.29 pp |
| Same, after swapping core's (0,1)/(1,0) tau cells to match penaltyblog | 210 | 0.032 pp | 0.004 pp |
| pb `max_goals` 8 instead of 15 (truncation effect on the 1X2/O-U/BTTS/DNB/AH rows above) | 210 | <0.03 pp change in max diff | - |

Worst cases: Shin, Carmarthen Town 1X2 [1.56, 4.30, 4.75]; grid, 1X2 away (1.27 pp).

### Finding 1: penaltyblog's DC grid helper has the off-diagonal tau cells swapped
- Dixon-Coles (1997), as reproduced by several sources ([impliedscore](https://impliedscore.com/dixon-coles-model/), [metricgate](https://metricgate.com/docs/dixon-coles-soccer-model/)): tau(0,1) = 1 + lambda_home x rho; tau(1,0) = 1 + lambda_away x rho. core.py matches.
- penaltyblog's fitted-model loss (`loss.pyx`, read from the shipped `loss.c`) also matches the paper.
- But `create_dixon_coles_grid` does `grid[1,0] *= 1+rho*home_lambda; grid[0,1] *= 1+rho*away_lambda` (opposite). Swapping core's cells reproduces penaltyblog to 0.03 pp, which pins the cause. Its fitted `DixonColesGoalModel` is not tested here; only the helper that accepts external lambdas, which is the one we would use.
- Not reported upstream as far as the 1 open issue shows. Worth an upstream issue, not our dependency.

### Finding 2 (for the core.py owner, not penaltyblog): `devig_shin` differs from the reference Shin
- penaltyblog and `shin` (mberk) agree to 0.0000 pp. core.py differs by up to 1.69 pp (mean 0.55) on the 1X2 trio.
- Cause (numerically confirmed): reference implementation uses the Strumbelj-style form `pi_i = (sqrt(z^2 + 4(1-z) q_i^2 / B) - z) / (2(1-z))` with B = booksum (sum of raw inverse odds). core.py omits the `/B`. A copy with `/B` matches `shin` to 2e-11 pp.
- Not asserted as a bug: core says it mirrors TS `shinDevig3`, and the [mberk/shin README](https://github.com/mberk/shin) does not print the formula (it cites Shin 1992/93, Strumbelj 2014, Jullien-Salanie 1994). Needs a read of Strumbelj (2014) against `PROMOTION_DEVIG_SHIN.md` before changing anything. The golden `fair` values for 1X2 are Shin from core, so a change would move goldens.
- Practical impact is small: 1X2 goes through Shin only as the partner/anchor; two-way markets use power (parity exact).

### Observation 3: golden key `ah_hcpn05_away` evaluates P(home wins) (0.374893 equals P(home win), also the quoted odds[0] side)
- core `model_probability` with `team="away", line=-0.5` returns the HOME win probability, which contradicts the docstring ("line is the HOME handicap"; an away bet at home -0.5 should be P(away+0.5) ~0.625). The golden is self-consistent with quoted odds[0], so this may be an intentional "quoted side" labelling. Flagging only; mapping it naively to penaltyblog produced a spurious 70 pp gap before I noticed.

### Edge behaviour
- core `devig_shin` rejects the double-chance trio (Sum inv ~ 2, "no interior Shin root"); penaltyblog `shin` silently returns a normalised trio ([0.336, 0.358, 0.306]) even though a double-chance book is not a 1X2 partition. core's refusal is the safer behaviour. `power` agrees exactly on that trio.

## Literature cross-check (>=2 independent sources per claim)
- **Power vs Shin vs multiplicative.** Clarke, Kovalchik, Ingram (2017), *Am. J. Sports Science* ([publisher](https://www.sciencepublishinggroup.com/article/10.11648/j.ajss.20170506.12)): power universally beats multiplicative and beats or equals Shin. Penaltyblog's own author, on 380 EPL 2024/25 closing-odds matches ([pena.lt](https://pena.lt/y/2025/09/14/from-biased-odds-to-fair-probabilities/)): RPS multiplicative 0.19724, Shin 0.19731, power 0.19739, "negligible" differences (efficient market). Both support power as core's default for two-way; neither says penaltyblog's implementation is better than ours.
- **DC vs Poisson vs bivariate Poisson.** pena.lt model comparison, Eredivisie 2023-24 test season, RPS ([post](https://pena.lt/y/2025/03/10/which-model-should-you-use-to-predict-football-matches/)): DC 0.1914 best, Poisson 0.1915, ZIP 0.1915, Bivariate Poisson 0.1916 worst (differences marginal). Second source: Winkelmann, Michels, Deutscher ([arXiv 2508.20075](https://arxiv.org/abs/2508.20075), rev. 2026-08-10) use a bivariate Dixon-Coles for UEFA qualification thresholds; I could not extract its model-comparison appendix from the PDF/HTML, so I do not cite its ranking. Net: evidence says DC is at least as good as the fancier models, which supports keeping core's DC grid and gives no reason to add bivariate/ZIP.
- Both penaltyblog-adjacent sources are by the library's author (not independent of it); the Clarke et al. paper is.

## What would change the decision
- Upstream fixes the helper's tau cells AND we later need a fitted team-strength model (MLE with time decay, ZIP, bivariate) that we do not want to write: then ADOPT as an optional offline research tool, still not in the live path.
- A future need for Elo/Pi ratings or quarter-line AH settlement beyond what `grid.py` provides: re-evaluate.
- Wheels/footprint shrink (e.g., a `penaltyblog-core` extra without plotting/scraping deps): reconsider as a runtime dependency.
- If the Shin question (Finding 2) is resolved in favour of the reference form, penaltyblog/`shin` become a useful permanent golden oracle for 1X2.

## Reproduction
Venv `%TEMP%\pbvenv` (Python 3.13.13; `pip install penaltyblog pip-audit shin`); scripts `%TEMP%\pbx\parity.py`, `p2.py`, `p3.py` (disposable, not committed). Commands: `python -m pip_audit`; `python parity.py`.
