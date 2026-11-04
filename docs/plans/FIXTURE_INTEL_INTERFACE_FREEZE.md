# Fixture Intelligence — frozen internal interfaces

**Status:** implementation freeze, 2026-10-26. Plan:
`docs/plans/FIXTURE_INTELLIGENCE_ENGINE_PLAN_2026_10_25.md`.
This file exists because several modules are written in parallel. Any change to a signature below
must be made here first and in every consumer in the same commit.

## Ownership (one writer per file)

| Owner task | Files (exclusive) |
|---|---|
| Phase 0 pin | `tools/oracle_engine/test_intel_absent_is_noop.py`, `docs/evidence/fixture_intel/phase0.json` |
| contract | `tools/oracle_engine/intel_contract.py`, `tools/oracle_engine/test_intel_contract.py` |
| alignment | `tools/oracle_engine/intel_alignment.py`, `tools/oracle_engine/test_intel_alignment.py` |
| registry+matrix | `tools/fixture_intel/sources.py`, `tools/fixture_intel/matrix.py`, `tools/fixture_intel/test_sources.py`, `tools/fixture_intel/test_matrix.py` |
| acquisition | `tools/fixture_intel/search_llm.py`, `tools/fixture_intel/verify_fetch.py`, `tools/fixture_intel/test_search_llm.py`, `tools/fixture_intel/test_verify_fetch.py` |
| orchestrator | `tools/fixture_intel/agent.py`, `tools/fixture_intel/merge.py`, `tools/fixture_intel/__init__.py`, `tools/fixture_intel/__main__.py`, `tools/fixture_intel/test_agent.py`, `tools/fixture_intel/test_merge.py` |
| params | `contract/method_params.json` (`intel` key only), `tools/oracle_engine/test_method_params.py`, `tools/oracle_engine/test_method_params_guard.py`, `docs/evidence/fixture_intel/phase4_redtests.md` |
| report+packet | `tools/oracle_engine/candidates.py`, `tools/oracle_engine/report.py`, `tools/oracle_engine/analyst.py`, `tools/oracle_engine/test_intel_report.py`, `tools/oracle_engine/test_intel_packet.py` |
| selection | `tools/oracle_engine/directive_select.py`, `tools/oracle_engine/test_intel_rank_tiebreak.py`, `tools/oracle_engine/test_intel_gate.py`, `tools/oracle_engine/test_intel_verdict.py` |
| golden | `tools/oracle_engine/test_intel_golden_4.py`, `tools/oracle_engine/fixtures/intel_golden_4.json` |

## `intel_contract.py`

```python
INTEL_STATUSES = ("complete", "partial", "unavailable")
REQUIRED_KEYS = ("version", "status", "generatedAtUtc", "ttlMinutes", "matrix", "sources", "alignment")
class IntelError(ValueError): ...

@dataclass(frozen=True)
class IntelBlock:
    raw: dict
    sha256: str                 # 16 hex chars, canonical-JSON hash
    status: str                 # one of INTEL_STATUSES
    generated_at: str | None    # ISO-8601 Z
    ttl_minutes: int | None
    matrix: dict                # {"coverageN": int, "rows": [...], "missing": [...]}
    sources: tuple              # tuple of source dicts
    alignment: dict             # {market_id: {agree, contradict, neutral, killerRows, support, contradicted}}
    blocked: tuple              # tuple of {"source","reason"}
    coverage_line: str
    @property
    def is_complete(self) -> bool          # status == "complete"
    @property
    def coverage_n(self) -> int            # matrix.coverageN, 0 when absent
    @property
    def source_count(self) -> int
    @property
    def ru_source_count(self) -> int       # sources with lang == "ru"

def parse_intel(ev: dict, *, now: str | None = None) -> IntelBlock | None
    # None when: key absent, value not a dict, or {"enabled": False} — the three "no-op" cases.
def validate_intel(obj: Any) -> tuple[list[str], list[str]]   # (errors, warnings); never raises
def intel_sha(obj: Any) -> str
def support_of(block: IntelBlock | None, market_id: str | None) -> float | None
def contradicted_of(block: IntelBlock | None, market_id: str | None) -> bool
def alignment_status(block: IntelBlock | None, market_id: str | None) -> str   # complete|partial|na
def is_stale(block: IntelBlock | None, now: str | None) -> bool
def intel_summary(block: IntelBlock | None) -> dict
    # keys: status, sha256, coverageN, sources, ruSources, blocked, coverageLine, ageMinutes, stale
```

Rules pinned by tests: absent/malformed ⇒ `None`, never an exception; `support_of` returns `None`
(never 50) when the market has no alignment entry; `contradicted_of` reads
`alignment[mid]["contradicted"]` and is `False` when unknown; a block older than its TTL is `stale`.

## `intel_alignment.py`

```python
FAMILIES = ("over", "under", "team_home_over", "team_away_over", "btts", "both_halves_under_no",
            "corners_total", "corners_home", "corners_away", "team_or_over")

def family_of(market_id: str | None, key: str | None = None) -> str | None
    # maps an allowed-markets id (ou_o25, tta_o35, btts_yes, bhu15_no, ou_u35, corners_*,
    # tth_o15 ...) to a family; None for anything unmodelled -> no intel action (fail-open)
def row_score(family: str, row: dict, line: float | None) -> int      # -1 | 0 | +1
def is_killer_row(family: str, row: dict, line: float | None) -> bool
def align_market(family, matrix: dict, sources: list[dict], *, coverage_n: int,
                 green: int = 0, applicable: int = 0,
                 weights=(0.40, 0.40, 0.20), row_weight=None,
                 support_min: float = 60.0) -> dict
    # -> {"agree","contradict","neutral","killerRows","support","contradicted","status"}
def build_alignment(matrix: dict, sources: list[dict], market_ids: list[str], *, **kw) -> dict
    # {market_id: align_market(...)}; skips ids whose family_of() is None
def support_from(a: float | None, b: float | None, c: float | None, weights) -> float | None
```

Pinned: `status == "partial"` when fewer than `minimums.recent_records_min` (4) scored rows exist for
the family, or `a`/`b` is undefined; a `partial` entry can never be `contradicted`; one killer row sets
`contradicted=True` regardless of `support`; `support` is `None` when `a` or `b` is undefined.

## `tools/fixture_intel/` package

```python
# sources.py
@dataclass(frozen=True)
class SourceSpec: id, name, lang, kind, independence_group, weight, tier, url_template, ttl_minutes
SOURCES: tuple[SourceSpec, ...]          # >= 25 entries, RU-language entries included
def by_id(source_id: str) -> SourceSpec | None
def panel(*, require_ru: bool = True) -> list[SourceSpec]
def dedupe_claims(claims: list[dict]) -> list[dict]      # §6.3 rules 1-3

# matrix.py
def build_matrix(ev: dict, *, now: str | None = None) -> dict
    # {"coverageN", "venueSplit", "rows":[{key,label,home,away,venueSplit,source,weight}], "missing":[]}
    # Tier A: sidecar data only, zero network.

# search_llm.py
def panel_claims(ev: dict, *, call_fn=None, limit_sources: int | None = None) -> dict
    # {"sources":[...], "blocked":[{"source","reason"}], "calls": int}
def build_prompt(ev: dict) -> str        # extends scrape_platform_predictions._build_prompt
def parse_panel(content: str) -> dict    # strict JSON; never invents a platform

# verify_fetch.py
def confirm_claim(claim: dict, *, fetch_fn=None) -> dict   # {"confirmed": bool|None, "reason": str}
def fetch_url(url: str, *, timeout: float = 15.0) -> dict  # {"status": int, "text": str, "reason": str}

# merge.py
def merge_intel(sidecar: Path, blocks: dict[str, dict]) -> dict
    # fill-only, idempotent, atomic (tmp+replace, pid-unique), mtime+size re-check before replace

# agent.py
def run_date(date: str, *, sidecar: Path | None = None, limit: int | None = None,
             dry_run: bool = False, no_llm: bool = False, fixture: str | None = None) -> dict
    # {"blocks": int, "status": {...counts}, "coverageLine": str, "blocked": [...], "calls": int,
    #  "merged": bool, "exitCode": 0|2|3}
```

`python -m tools.fixture_intel --date Y-MM-DD [--limit N] [--fixture ID] [--dry-run] [--no-llm]`.
## Engine consumption (report / packet / selection)

```python
# candidates.py — attached next to newsIntel (ev_n pattern at :482)
ev_n = {**ev, "newsIntel": news, "intel": intel_raw}   # intel_raw is the RAW dict or absent
cand["intelSupport"] = float | None                    # from intel_contract.support_of
cand["intelContradicted"] = bool
# report.py
def intel_section(fx: dict) -> dict | None             # matrix count, sources+urls, support table
# analyst.py — packet gains intel.* keys only when a block exists
# directive_select.py
#   Phase 3: intel_support appended LAST in k_f, -1.0 when None (never breaks a non-tie)
#   Phase 4: one eligibility line + one tier downgrade, only when intel.enabled and status == complete
#   Phase 5: pick record gains intelVerdict in {KEEP, DOWNGRADE, SWITCH, VETO} with `to`
```

## Flags (default off)

`method_params.intel`: `enabled=false`, `gate="off"`, `rank="off"`, `min_sources=10`,
`min_prediction_sources=6`, `min_matrix_rows=15`, `require_ru_source=true`, `support_min=60`,
`switch_delta=10`, `weights={matrix:0.40,sources:0.40,green:0.20}`,
`row_weight={model:1.0,source:0.7,soft:0.25}`, `max_fixtures=60`, `max_panel_calls_per_day=120`,
`max_confirm_fetches_per_fixture=3`, `ttl_minutes={predictions:360,news:120,matrix:10080}`,
`retention_days=30`.

**Every consumer must be a no-op when `enabled` is false.** That is the licence for the whole feature.



