"""Step 6 — SportyBet endpoint-coverage audit matrix.

Answers the owner's standing question for every endpoint the Phase-1 network
capture saw: "is this endpoint SCRAPED today, is its payload FORWARDED into the
sidecar the engine reads, and is the resulting field CONSUMED by the engine?"

Sources of truth (never guessed):
  * `.tmp/api_discovery/sportybet_endpoint_map.json` — the 93 captured templates
  * the repo itself — a template is "referenced" when its distinctive path
    fragment appears in a scraper (tools/*.py, apps/**), in the runtime
    adapters (packages/runtime/src/**) or in the engine
    (packages/engine/src/**)

Outputs `.tmp/endpoint_matrix.json` + a human table on stdout. Report-only:
it never mutates the pipeline, and it marks a template UNKNOWN rather than
claiming coverage it cannot prove.

Usage:  python tools/endpoint_matrix.py [--json .tmp/endpoint_matrix.json]
"""
from __future__ import annotations

import argparse
from urllib.parse import urlsplit
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MAP = os.path.join(ROOT, ".tmp", "api_discovery", "sportybet_endpoint_map.json")

# Windows consoles default to cp1252 — force UTF-8 so the report can print the
# odd non-ASCII character without a UnicodeEncodeError killing the run.
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    except (AttributeError, OSError):
        pass

# Where a reference may live, and what a hit there MEANS.
LAYERS = (
    ("scraped", ("tools", "apps"), "the daily scrape / capture calls this template"),
    ("adapter", ("packages/runtime/src",), "the runtime adapter forwards its payload"),
    ("engine", ("packages/engine/src",), "the engine consumes the forwarded field"),
)

# The engine's stats manifest — parsed LIVE from statsConsumption.ts so the
# matrix can never drift from the engine's own source of truth.
ENGINE_STATS_TS = os.path.join(
    ROOT, "packages", "engine", "src", "marketsV3", "statsConsumption.ts"
)

# ── Step-6 closure (2026-09-18): fragment → rawScraped `stats` lake keys ────
# The literal-grep layers above CANNOT see through the scraper's rename: the
# gismo endpoint's payload is parsed by tools/scrape_fixtures.py into a lake
# key (e.g. stats_season_teamscoringconceding → stats["scoringConceding"])
# that the engine consumes via its manifest. Each entry records the evidence:
# the scraper line(s) that fetch the fragment and the lake key(s) it populates.
# A fragment is CONSUMED when every mapped lake key carries a non-"none" tier
# in the engine manifest; a "none" tier (goalMinutes/injuries, P8 SIR-token
# shells) is honest "shell" wiring, not a gap.
LAKE_KEY_MAP: dict[str, dict] = {
    "stats_match_form": {"lakeKeys": ["form"]},
    "stats_season_tables": {"lakeKeys": ["standings"]},
    "stats_season_goals": {"lakeKeys": ["goals"]},
    "stats_team_versusrecent": {"lakeKeys": ["h2h"]},
    "stats_season_fixtures": {"lakeKeys": ["congestion"]},
    "match_funfacts": {"lakeKeys": ["commentary"]},
    "stats_season_uniqueteamstats": {"lakeKeys": ["possessionValue"]},
    "stats_team_lastxextended": {
        "lakeKeys": ["recentCorners", "recentCornersAgainst", "recentGoals", "recentMatchDetails"]
    },
    "stats_season_teamscoringconceding": {"lakeKeys": ["scoringConceding"]},
    "stats_season_teamdisciplinary": {"lakeKeys": ["disciplinary"]},
    "stats_season_teampositionhistory": {"lakeKeys": ["positionHistory"]},
    "stats_season_topgoals": {"lakeKeys": ["topGoals"]},
    "stats_team_squad": {"lakeKeys": ["squadAverages"]},
    "stats_match_lineup": {"lakeKeys": ["lineup"]},
    "stats_season_topassists": {"lakeKeys": ["topAssists"]},
    "stats_team_info": {"lakeKeys": ["teamProfiles"]},
    "stats_match_stats": {"lakeKeys": ["matchStats"]},
    # P8 SIR-token shells — captured via _probe_first_gismo but the no-auth
    # host returns nothing, so the lake keys never populate (scrape_fixtures.py
    # #21/#22). Manifest tier is "none" — blocked on a credentialed token.
    "stats_match_goalminutes": {"lakeKeys": ["goalMinutes"]},
    "stats_team_goalminutes": {"lakeKeys": ["goalMinutes"]},
    "stats_season_goalminutes": {"lakeKeys": ["goalMinutes"]},
    "stats_team_injurylist": {"lakeKeys": ["injuries"]},
    "stats_team_injuries": {"lakeKeys": ["injuries"]},
    "stats_season_injurylist": {"lakeKeys": ["injuries"]},
    # match_info supplies the team ids/uids EVERY uid-keyed gismo fetch keys
    # on, plus the venue block (stats["venue"] ← _parse_venue(mi_data)).
    "match_info": {"lakeKeys": ["venue"]},
    "stats_season_overunder": {"lakeKeys": ["overunder"]},
}

# Acquisition-layer endpoints: real pipeline inputs that are NOT per-fixture
# stats payloads, so the stats manifest cannot prove them. Each carries the
# concrete consumption evidence (URL-substring match — these path fragments
# are unambiguous).
ACQUISITION_URL_REASONS: dict[str, str] = {
    "pcUpcomingEvents": (
        "THE SLATE SOURCE — the 3 listing sweeps (todayGames + upcoming + 3-day) "
        "→ _sportybet_event_to_record → sidecar events; the engine analyzes this "
        "universe (scrape_fixtures.py #sweeps, fetch_sportybet_api.py "
        "fetch_today_listing)"
    ),
    "factsCenter/event": (
        "per-fixture odds/markets payload → _parse_odds → sidecar `odds` "
        "(scrape_fixtures.py: _SB_EVENT_URL, #1 Markets)"
    ),
    "banned/events": (
        "eventIds barred from coupon activity — an acquisition-level slate "
        "filter (fetch_sportybet_api.fetch_banned_events, fail-open)"
    ),
    "outrightEvents": (
        "feeds build_outright_prior: the weekly league-strength prior + "
        "oddsBoost honesty flag (fetch_sportybet_api.py)"
    ),
    "popularAndSportList": (
        "acquisition plumbing — sport/league listing for the sweep config "
        "(fail-open; no per-fixture payload)"
    ),
    "factsCenter/sportList": (
        "browser variant of the sport taxonomy — the pipeline's taxonomy comes "
        "from popularAndSportList's sportList field "
        "(fetch_sportybet_api.py:237-244, build_fixture_feed.py); no separate "
        "fetch by design"
    ),
    "cutbet": (
        "cutbet availability config — low-priority operational note only "
        "(fetch_sportybet_api.fetch_cutbet_config); no engine input"
    ),
}

# Platform endpoints with NO pipeline use — recorded so the matrix proves the
# gap is deliberate (URL-substring match).
UNUSED_URL_REASONS: dict[str, str] = {
    "sportySim": (
        "sportySim virtual-simulation games config — virtual football, not "
        "real fixtures; no engine input by design"
    ),
    "promotion/": (
        "bonus/promotion plumbing — marketing config, no engine input"
    ),
    "common/config": (
        "platform common-config query — site plumbing, no engine input"
    ),
    "orderedSportList": (
        "browser-captured listing chrome — the equivalent taxonomy is fetched "
        "via popularAndSportList (fetch_sportybet_api.py:203); no separate "
        "fetch by design"
    ),
    "outrightEventSize": (
        "browser-captured listing pagination size — the repo's 3 "
        "pcUpcomingEvents sweeps carry their own pagination; no separate "
        "fetch by design"
    ),
}

# Endpoints that are NOT engine inputs by design — each carries the reason so
# the matrix can prove "deliberately unused" instead of looking like a gap.
DELIBERATE_UNUSED: dict[str, str] = {
    "getOddsKey": (
        "odds-key plumbing for booking/odds-refresh (fetch_sportybet_api.py, "
        "refresher_odds_delta.py, apps/booking); prices reach the engine via the "
        "captured fr-market-row catalogue, never this API"
    ),
    "installations": (
        "device/push-registration config — no football data, no engine input"
    ),
    "namespaces": (
        "external-firebase remote-config namespace fetch — third-party host, "
        "not ours to scrape; carries no match data"
    ),
    "getPages": (
        "SPA navigation scaffold (pages/getPages) — site chrome, not fixture data"
    ),
}

# The /ng/m/cms/pages/export/* family — CMS site chrome shared by every page.
# Individual fragment keys below (the matrix matches the distinctive last
# path segment) so a future data-bearing export page cannot hide behind the
# blanket reason.
_CMS_CHROME_REASON = (
    "CMS site chrome (ng/m/cms/pages/export) — static UI copy/layout, no "
    "fixture data, no engine input"
)
for _cms in (
    "common_bet_ways",
    "common_dates",
    "page_login",
    "page_deactivate",
    "odds_format",
    "common_sports",
    "pc_layout_right",
    "html_tag",
    "image_url",
    "main_footer",
    "sportybet_site_status",
    "common_helps",
    "common_games",
    "bet_builder",
):
    DELIBERATE_UNUSED[_cms] = _CMS_CHROME_REASON


def rel(p: str) -> str:
    return os.path.relpath(p, ROOT).replace("\\", "/")


def source_files() -> list[tuple[str, str]]:
    """(layer, relative path) for every source file we may grep."""
    out: list[tuple[str, str]] = []
    for layer, dirs, _ in LAYERS:
        for d in dirs:
            base = os.path.join(ROOT, d)
            for dirpath, _dirnames, filenames in os.walk(base):
                if any(skip in dirpath for skip in ("node_modules", "dist", ".git", "__pycache__")):
                    continue
                for fn in filenames:
                    if fn.endswith((".py", ".ts", ".mjs", ".js")):
                        out.append((layer, os.path.join(dirpath, fn)))
    return out


def fragments(url_template: str) -> list[str]:
    """Distinctive search fragments for a template.

    Uses the last NAMED path segments only: concrete ids (all digits) and
    `{placeholder}` suffixes carry no signal and would misreport a perfectly
    scraped endpoint as a gap, so they are stripped before matching.
    """
    path = urlsplit(url_template).path
    segs = []
    for raw in path.split("/"):
        s = re.sub(r"\{[^}]*\}", "", raw).strip()
        if not s or s.isdigit():
            continue
        if s.lower() in ("sportybet", "com", "api", "www", "ng", "gismo", "etc:utc", "en", "v1", "v2"):
            continue
        if len(s) >= 5:
            segs.append(s)
    return segs[-2:]


def kind_of(url_template: str) -> str:
    """Who owns the endpoint — only SportyBet-owned ones gate the pipeline."""
    host_path = url_template.lower()
    if "gismo/" in host_path:
        return "gismo-stats"
    if "factscenter" in host_path:
        return "sportybet-api"
    if "firebase" in host_path or "/v1/projects/" in host_path:
        return "external-firebase"
    return "other"


def parse_engine_manifest() -> tuple[dict[str, str], list[str]]:
    """Extract (tier map, universe list) from statsConsumption.ts.

    Regexes over the TS source keep statsConsumption.ts the single source of
    truth — no mirrored constants to drift.
    """
    with open(ENGINE_STATS_TS, encoding="utf-8") as fh:
        body = fh.read()
    tiers = {
        m.group(1): m.group(2)
        for m in re.finditer(r'(\w+):\s*"(price|gate|report|none)"', body)
    }
    uni_m = re.search(r"SPORTYBET_STATS_UNIVERSE[^=]*=\s*\[(.*?)\]", body, re.S)
    # NOTE the [A-Za-z0-9] class: "h2h" carries a digit — a letters-only class
    # silently drops it and the parity test catches the drift.
    universe = re.findall(r'"([A-Za-z0-9]+)"', uni_m.group(1)) if uni_m else []
    return tiers, universe


def decide_row(
    frags: list[str],
    refs: dict[str, list[str]],
    tiers: dict[str, str],
    tpl: str,
) -> tuple[str, str, list[dict]]:
    """Step-6 decision for one template row.

    Returns (decision, decisionReason, lakeKeyDetails). decision ∈:
      consumed          — mapped lake keys all carry a non-"none" engine tier
      shell             — wired to a capture shell whose tier is "none" (P8)
      acquisition       — real pipeline input (slate source / odds feed /
                          slate filter / derived prior), not a stats payload
      deliberate-unused — recorded reason: no engine input by design
      external-config   — third-party host (firebase remote config)
      unexplained       — none of the above (the tool FAILS on this)
    """
    flows = bool(refs.get("scraped") or refs.get("adapter"))
    mapped: list[tuple[str, list[str]]] = [
        (fr, LAKE_KEY_MAP[fr]["lakeKeys"]) for fr in frags if fr in LAKE_KEY_MAP
    ]
    if mapped and flows:
        details = [
            {"key": k, "tier": tiers.get(k, "MISSING")}
            for _fr, keys in mapped
            for k in keys
        ]
        shell_keys = sorted({d["key"] for d in details if d["tier"] == "none"})
        if all(d["tier"] in ("price", "gate", "report") for d in details):
            keys = ", ".join(sorted({d["key"] for d in details}))
            return "consumed", f"lake keys {keys} consumed via the engine manifest", details
        keys = ", ".join(sorted({d["key"] for d in details}))
        if shell_keys and len(keys) > len(", ".join(shell_keys)):
            return (
                "shell",
                f"lake key(s) {keys}: consumed part + P8 SIR-token shell tier-none",
                details,
            )
        return (
            "shell",
            f"lake key(s) {keys} wired to a P8 SIR-token capture shell "
            "(manifest tier none) — blocked on a credentialed token",
            details,
        )
    for needle, reason in ACQUISITION_URL_REASONS.items():
        if needle in tpl:
            return "acquisition", reason, []
    for needle, reason in UNUSED_URL_REASONS.items():
        if needle in tpl:
            return "deliberate-unused", reason, []
    for fr in frags:
        if fr in DELIBERATE_UNUSED:
            return "deliberate-unused", DELIBERATE_UNUSED[fr], []
    if kind_of(tpl) == "external-firebase":
        return (
            "external-config",
            "third-party firebase remote config — no match data, not ours to scrape",
        )
    return "unexplained", "", []


def classify_rows(
    endpoints: list[dict], files: list[tuple[str, str]], cache: dict[str, str]
) -> list[dict]:
    """Build the full matrix rows (layer statuses + Step-6 decisions)."""
    tiers, _universe = parse_engine_manifest()
    rows = []
    for i, ep in enumerate(endpoints):
        tpl = ep.get("urlTemplate") or ""
        frags = fragments(tpl)
        kind = kind_of(tpl)
        refs: dict[str, list[str]] = {layer: [] for layer, _d, _m in LAYERS}
        for layer, p in files:
            body = cache[p]
            if frags and any(fr in body for fr in frags):
                refs[layer].append(rel(p))
        # engine-consumed requires the ADAPTER to forward first; report the
        # strongest layer that referenced the template.
        if refs["engine"] and refs["adapter"]:
            status = "CONSUMED"
        elif refs["scraped"] and refs["adapter"]:
            status = "FORWARDED"
        elif refs["scraped"]:
            status = "SCRAPED"
        elif refs["adapter"] or refs["engine"]:
            status = "REFERENCED-ONLY"
        else:
            status = "GAP"
        # A third-party host (Firebase remote config) is not ours to scrape.
        if status == "GAP" and kind == "external-firebase":
            status = "EXTERNAL"
        if not frags:
            status = "UNVERIFIABLE"
        decision, decision_reason, lake_keys = decide_row(frags, refs, tiers, tpl)
        rows.append(
            {
                "i": i,
                "urlTemplate": tpl,
                "kind": kind,
                "hits": ep.get("hits"),
                "shapeStable": ep.get("shapeStable"),
                "needsLLM": ep.get("needsLLM"),
                "fragments": frags,
                "status": status,
                "decision": decision,
                "decisionReason": decision_reason,
                "lakeKeys": lake_keys,
                "refs": {k: v[:4] for k, v in refs.items()},
            }
        )
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default=os.path.join(ROOT, ".tmp", "endpoint_matrix.json"))
    args = ap.parse_args()

    with open(MAP, encoding="utf-8") as f:
        doc = json.load(f)
    endpoints = doc.get("endpoints") or []

    files = source_files()
    cache: dict[str, str] = {}
    for _layer, p in files:
        try:
            with open(p, encoding="utf-8", errors="replace") as fh:
                cache[p] = fh.read()
        except OSError:
            cache[p] = ""

    rows = classify_rows(endpoints, files, cache)

    order = {
        "GAP": 0,
        "UNVERIFIABLE": 1,
        "REFERENCED-ONLY": 2,
        "SCRAPED": 3,
        "FORWARDED": 4,
        "CONSUMED": 5,
        "EXTERNAL": 6,
    }
    rows.sort(key=lambda r: (order[r["status"]], -(r["hits"] or 0)))

    summary: dict[str, int] = {}
    for r in rows:
        summary[r["status"]] = summary.get(r["status"], 0) + 1

    # ── Step-6 closure accounting ────────────────────────────────────────────
    # Every template must be either engine-consumed, wired to a capture shell,
    # or carry a recorded deliberate-unused reason. An unexplained endpoint is
    # a HARD FAIL (exit 2) — silent drift back into gap-dom is the failure
    # mode this closure exists to prevent.
    decision_summary: dict[str, int] = {}
    for r in rows:
        decision_summary[r["decision"]] = decision_summary.get(r["decision"], 0) + 1
    unexplained = [r for r in rows if r["decision"] == "unexplained"]
    if unexplained:
        print(
            "ENDPOINT-MATRIX FAIL — unexplained endpoints (wire each one or record",
            flush=True,
        )
        print("a deliberate-unused reason in tools/endpoint_matrix.py):", flush=True)
        for r in unexplained:
            print(
                f"  #{r['i']} hits={r['hits']} {urlsplit(r['urlTemplate']).path}",
                flush=True,
            )
        return 2

    if args.json:
        os.makedirs(os.path.dirname(os.path.abspath(args.json)), exist_ok=True)
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "generatedAt": doc.get("generatedAt"),
                    "templates": len(rows),
                    "summary": summary,
                    "decisionSummary": decision_summary,
                    "rows": rows,
                },
                f,
                indent=2,
            )

    print(f"endpoint templates: {len(rows)}")
    for k in ("GAP", "REFERENCED-ONLY", "SCRAPED", "FORWARDED", "CONSUMED"):
        print(f"  {k:16s} {summary.get(k, 0)}")
    print("step-6 decisions:")
    for k in (
        "consumed",
        "shell",
        "acquisition",
        "deliberate-unused",
        "external-config",
        "unexplained",
    ):
        print(f"  {k:18s} {decision_summary.get(k, 0)}")
    print()
    print("-- NON-CONSUMED (the actionable set, each with its decision) --")
    for r in rows:
        if r["status"] not in ("CONSUMED", "EXTERNAL"):
            path = urlsplit(r["urlTemplate"]).path
            print(f"  [{r['status']:15s}] hits={r['hits']:<3} {path}")
            print(f"       → {r['decision']}: {r['decisionReason']}")
    print()
    print(f"matrix → {rel(os.path.abspath(args.json))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())