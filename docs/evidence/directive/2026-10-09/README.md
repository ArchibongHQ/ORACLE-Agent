# 2026-10-09 regression fixture (owner-approved, plan D22)

Frozen inputs and outputs of the 2026-10-09 independent, green-flag-first
analysis. Approved by the owner as a regression fixture: the Python engine and
the verification engine must both reproduce `session_outputs/myindep.json`.

| File | What it is |
|---|---|
| `sportybet_sidecar_2026-10-09.json.gz` | Raw sidecar: 371 events, scraped 2026-10-09T08:48:44Z |
| `session_scripts/myindep.py` | **Reference method**: per-family λ, slate calibration, per-market de-bias, green flags vs fair, selection |
| `session_scripts/myslips.py` | Slip builder: Bankers, Goals, Goal-rich, 39-acca and Full, with live re-price + bound-market checks |
| `session_scripts/{adj,indep,sel,support3,build,acca,topf}.py` | Earlier EV-first and support-only attempts, kept as evidence of the mistakes the method fixes |
| `session_outputs/myindep.json` | Reference output: 239 upcoming fixtures, calibration `cal = (H=1.04, rho=-0.10, S=1.05)`, 71 STRONG + 4 SUPPORTED picks with per-family p, fair and votes |
| `session_outputs/my_codes.json` | Booked slips: Bankers Q24CQ2, Goals Q8V7TY, Goal-rich LCW646, 39-acca WT6KZ9, Full TCQK8S. Legs are post-live-reprice. |
| `ORACLE_DAILY_SLATE_PROMPT.md` | v5 directive (input to the plan) |
| `oracle-agent-slate-2026-10-09.html` | Another agent's slate from the same day (comparison only) |

**Clock.** The reference run's "now" was about 14:21Z, and fixtures kicking off within 25 minutes of "now" were excluded. A reproduction should therefore pin the **analysed fixture set** (`out[].eid` in `myindep.json`) rather than rely on the clock alone. For borderline kickoffs (14:45 to 14:50Z), the eid set is authoritative.
