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
                "refs": {k: v[:4] for k, v in refs.items()},
            }
        )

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

    if args.json:
        os.makedirs(os.path.dirname(os.path.abspath(args.json)), exist_ok=True)
        with open(args.json, "w", encoding="utf-8") as f:
            json.dump(
                {
                    "generatedAt": doc.get("generatedAt"),
                    "templates": len(rows),
                    "summary": summary,
                    "rows": rows,
                },
                f,
                indent=2,
            )

    print(f"endpoint templates: {len(rows)}")
    for k in ("GAP", "REFERENCED-ONLY", "SCRAPED", "FORWARDED", "CONSUMED"):
        print(f"  {k:16s} {summary.get(k, 0)}")
    print()
    print("-- GAPS / PARTIAL (the actionable set) --")
    for r in rows:
        if r["status"] in ("GAP", "REFERENCED-ONLY", "SCRAPED"):
            path = urlsplit(r["urlTemplate"]).path
            print(f"  [{r['status']:15s}] hits={r['hits']:<3} {path}")
    print()
    print(f"matrix → {rel(os.path.abspath(args.json))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())