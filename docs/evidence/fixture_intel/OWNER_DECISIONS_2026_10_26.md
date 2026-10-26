# Owner decisions — fixture intelligence (2026-10-26)

Plan §11 reserves seven decisions. They are taken here, in the owner's words ("proceed with
the recommendations and decide what's best for the others"), together with what each one
changes and — more importantly — what it does **not** authorise.

**Nothing here flips a flag.** `contract/method_params.json` still ships
`intel.enabled=false`, `gate="off"`, `rank="off"`. The flip stays gated on the red-test
inventory being executed, which is separate work with its own review.

| # | Decision | Chosen | Why this one |
|---|---|---|---|
| D-1 | Does intel get veto power? | **(b) veto only where the matrix is complete** | It is the plan's recommendation and the code already behaves this way (§4.5 row 6 makes partial/unavailable blocks inert). (a) leaves the Crevillente case — the case the whole feature exists for — unhandled; (c) lets a 6-row fixture kill a good leg. |
| D-2 | Tier-B scope | **(a) ~60 fixtures with an eligible candidate** | (c) is a 10× panel cost for fixtures that cannot be booked; (b) pays for fixtures whose only candidates already failed the gates. Enforced by `max_fixtures=60` + `min_matrix_rows=15`. |
| D-3 | Russian-language source | **(a) mandatory ≥1 for the completeness test** | The panel is the *independent* check; a monolingual panel claiming "10 sources" is the echo chamber §6.3 exists to prevent. The plan's lower-tier tolerance (b) is deferred with the reason stated below, not silently applied. |
| D-4 | Paid panel ceiling | **120 calls/day, hard-capped** | One first pass + one T−2h refresh on 60 fixtures. Enforced in `agent._run_locked`; every call is counted in the audit row — an uncapped agent is the only part of this plan that can bill without bound. |
| D-5 | Persist intel? | **(a) yes — dated archive** | Without history the Phase 7 `support` calibration can never run. Implemented as one JSONL per date under `.tmp/fixture_intel/history/<date>.jsonl` (`tools/fixture_intel/history.py`), pruned by `retention_days`. **Deviation, stated:** the plan says Parquet; the package is stdlib-only by repo rule, so the archive is JSONL and a lake job reads it with `pandas.read_json(path, lines=True)`. The schema is flat and stable. |
| D-6 | Show `support%` to the owner before calibration? | **(a) yes, labelled `uncalibrated`** | The readable support table is the feature's value. The report card now carries `supportCalibration: "uncalibrated"` on every intel section, so the number can never be read as a calibrated probability. |
| D-7 | Sequencing vs the companion plan | **(a) companion A4 (`p_min`) first** | A4 is a two-hour change with a measured root cause; this plan is multi-week. Phase 3 must also not share a slate with A3 (two rank changes at once produce a board nobody can attribute). A4 is the next engine PR, not part of this work. |

## Decisions taken on the owner's behalf, where the plan was silent

Engineering calls inside the plan's constraints, recorded so they can be reversed deliberately
rather than discovered.

| Topic | Decision | Why |
|---|---|---|
| Panel key naming (§5.5 says `no_key`) | keep the code's **`no_api_key`**, amend the plan | The reason string is written into `blocked[]` and read by the coverage line; `no_api_key` says which key. Only the plan text was wrong. |
| Audit location (§5.4 says `.tmp/fixture_intel/{date}/audit.jsonl`) | **`.tmp/fixture_intel/<date>/audit.jsonl`**, as the plan says | The code defaulted to `docs/evidence/fixture_intel/audit_<date>.jsonl` — a cron run wrote into the *tracked* evidence directory. Repo hygiene, not preference. `--audit-dir` (now a real CLI flag) and `run_date(audit_dir=…)` both still override. |
| Lock file (§5.4 says `tools/fixture_intel/.lock`) | **keep per-sidecar `<sidecar>.intel.lock`**, amend the plan | A global lock would serialise runs against *different* sidecars (a debugging run on a frozen capture would block tonight's scrape) for no gain: the thing being protected is one sidecar. |
| §5.4 "quotes capped (≤280) and stored verbatim" | **truncate at a word boundary to ≤280, mark `truncated: true`** | The two halves conflict. Verbatim-or-nothing drops a usable claim; truncation with an explicit marker is neither a paraphrase nor a silent edit. |
| §5.5 "matrix <15 rows → the fixture is reported `intel thin`" | **`thin` count in the coverage line + fixture ids in the audit row** | No free-form block field survives `parse_intel` and the contract is frozen; the coverage line is the run's own summary, which is where §5.4 says such a fact belongs. |
| `intel.min_prediction_sources = 6` | **wired, and stated as currently non-binding** | `parse_panel` stamps `kind` from the registry; completeness now requires ≥6 prediction-class sources. Today every panel claim is prediction-class, so it cannot bind; it exists for the day a stats-class source enters the panel. |
| `intel.retention_days = 30` | **enforced on the archive AND on the audit trail** | Both live under `.tmp/fixture_intel/` and both grow one file per slate. `history.prune` prunes the archive by dated filename; `history.prune_audit` does the same for the per-date audit directories, so the window bounds everything the intake writes rather than only half of it. |

## What is still owner-gated (unchanged by this document)

1. **The flip.** `enabled` / `gate` / `rank`. Prerequisites: `phase4_redtests.md` executed
   (each listed pin re-based or recorded as an accepted delta) and the measured `gate` delta
   accepted — **14-19 picks per slate** on the four measured slates (`phase4.json`).
2. **The first paid panel run.** D-4 authorises the ceiling, not the spend. A run costs
   roughly 60 calls; it is the one action here that spends money, so it takes an explicit go.
3. **Phase 7** (`support` as a rank key, 1X2). Gated on ≥150 scored picks; no data exists yet.
4. **Cron wiring.** A row in `docs/PIPELINE_MAP.md` §4 needs a runner that exists. The agent is
   standalone-runnable today (`python -m tools.fixture_intel --date …`).
