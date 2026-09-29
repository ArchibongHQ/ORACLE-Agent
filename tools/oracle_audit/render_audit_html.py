#!/usr/bin/env python3
"""ORACLE audit HTML renderer (C5) — `oracle-audit-{date}.html`.

Reads the audit's own JSON artifact (never the engine's — the engine is
already quoted inside it) and renders the independent board with the same
house conventions as render_top39_html.py: esc() on every owner-derived
string, full-value <details> evidence blocks, and Telegram-budget part
splitting (`-part{i}of{n}` siblings, the shape reportFiles.collectHtmlParts
expects — the oversized primary is never sent).

Usage:  python tools/oracle_audit/render_audit_html.py [YYYY-MM-DD] [--budget N]
"""
from __future__ import annotations

import html
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
AUDIT_DIR = ROOT / ".tmp" / "audit"
DEFAULT_BUDGET = 45 * 1024 * 1024


def esc(v) -> str:
    return html.escape(str(v), quote=True)


def _pick_row(i: int, c: dict) -> str:
    s0 = c.get("step0") or {}
    return (
        "<tr><td>" + str(i) + "</td><td>"
        + esc(c.get("home", "")) + " v " + esc(c.get("away", "")) + "</td><td>"
        + esc(c.get("league", "")) + "</td><td>"
        + esc(c.get("selection", "")) + "</td><td>"
        + str(c.get("bookOdds", "")) + "</td><td>"
        + str(round((c.get("modelProb") or 0) * 1000) / 10) + "</td><td>"
        + str(round((c.get("edgePp") or 0) * 1000) / 10) + "</td><td>"
        + str(c.get("signalsSupported", 0)) + "/" + str(c.get("signalsApplicable", 0)) + "</td><td>"
        + esc(str(s0.get("verdict", "not-checked"))) + "</td><td>"
        + str(c.get("score", "")) + "</td></tr>"
    )


def _pick_detail(i: int, c: dict) -> str:
    sigs = "".join(
        "<li>" + esc(s.get("label", "")) + ": " + esc(s.get("value", "")) + "</li>"
        for s in (c.get("signals") or [])
        if s.get("supports") is True
    ) or "<li>no supporting signals quoted</li>"
    s0 = c.get("step0") or {}
    eng = s0.get("engine") or {}
    eng_html = (
        "<li>engine: " + esc(eng.get("market", "")) + " @ " + str(eng.get("odds", ""))
        + " · tallyScore " + str(eng.get("tallyScore", ""))
        + " · grade " + esc(str(eng.get("grade", ""))) + "</li>"
        if eng else "<li>engine: no seat quoted</li>"
    )
    lam = c.get("lambda") or {}
    return (
        "<details><summary>" + str(i) + ". "
        + esc(c.get("home", "")) + " v " + esc(c.get("away", ""))
        + " — " + esc(c.get("selection", "")) + "</summary><ul>"
        + "<li>model " + str(round((c.get("modelProb") or 0) * 10000) / 100)
        + "% vs de-vigged " + str(round((c.get("marketFair") or 0) * 10000) / 100)
        + "% (edge +" + str(round((c.get("edgePp") or 0) * 10000) / 100)
        + "pp, EV " + str(round((c.get("ev") or 0) * 10000) / 100) + "%)</li>"
        + "<li>lambda H " + str(lam.get("lh", "")) + " / A " + str(lam.get("la", ""))
        + " · sources " + esc(", ".join(c.get("sources") or [])) + "</li>"
        + "<li>STEP 0: <b>" + esc(str(s0.get("verdict", "not-checked"))) + "</b>"
        + ((" (" + esc(str(s0.get("reason"))) + ")") if s0.get("reason") else "") + "</li>"
        + eng_html
        + "</ul><p>Confirming signals:</p><ul>" + sigs + "</ul></details>"
    )


def _sections(data: dict) -> "list[str]":
    sc = data.get("step0Census") or {}
    gov = (
        "<div class=\"summary\"><h2>Governance</h2>"
        + "<p>Sidecar <b>" + str(data.get("sidecarEvents", 0)) + "</b> · analyzed <b>"
        + str(data.get("fixturesAnalyzed", 0)) + "</b> · qualified <b>"
        + str(data.get("qualifiedCandidates", 0)) + "</b> · selected <b>"
        + str(len(data.get("top39", []))) + "</b>.</p>"
        + "<p>Status mix: " + esc(str(data.get("statusMix", {}))) + "</p>"
        + "<p>Gates: " + esc(str(data.get("gateThresholds", {}))) + "</p>"
        + ("<p>STEP 0 (" + esc(str(sc.get("mode", ""))) + "): verdicts "
           + esc(str(sc.get("verdicts", {}))) + " · reasons "
           + esc(str(sc.get("reasons", {}))) + ".</p>" if sc else "")
        + "<p>The engine is quoted, never consumed — a divergence is a finding, not a failure.</p></div>"
    )
    table = (
        "<div class=\"tblwrap\"><table><thead><tr><th>#</th><th>Fixture</th>"
        "<th>League</th><th>Selection</th><th>Odds</th><th>Model %</th><th>Edge pp</th>"
        "<th>Signals</th><th>STEP 0</th><th>Score</th></tr></thead><tbody>"
        + "".join(_pick_row(i, c) for i, c in enumerate(data.get("top39", []), 1))
        + "</tbody></table></div>"
    )
    details = "".join(_pick_detail(i, c) for i, c in enumerate(data.get("top39", []), 1))
    ds = data.get("divergenceSummary") or {}
    div = (
        "<div class=\"summary\"><h2>Mispricing (audit-side)</h2>"
        + "<p>Examined <b>" + str(ds.get("candidatesExamined", 0)) + "</b> · groups <b>"
        + str(ds.get("marketGroups", 0)) + "</b> · blind spots <b>"
        + str(ds.get("blindSpotCount", 0)) + "</b>.</p>"
        + "<p>Divergence is evidence about the book, never about the fixture.</p></div>"
    )
    res = data.get("reserves") or []
    reserves = (
        "<div class=\"summary\"><h2>Reserves</h2><ul>"
        + "".join(
            "<li>" + esc(c.get("home", "")) + " v " + esc(c.get("away", ""))
            + " — " + esc(c.get("selection", "")) + " @ " + str(c.get("bookOdds", "")) + "</li>"
            for c in res
        )
        + "</ul></div>" if res else ""
    )
    return [gov, table, details, div, reserves]


def _wrap(date: str, body: str, part_note: str = "") -> str:
    return (
        "<!doctype html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">\n"
        "<title>ORACLE independent audit — " + esc(date) + part_note + "</title></head>\n"
        "<body><div class=\"wrap\">\n<h1>ORACLE independent audit — " + esc(date) + part_note + "</h1>\n"
        + body + "\n</div></body></html>"
    )


def render(data: dict, date: str, budget: int = DEFAULT_BUDGET) -> "list[tuple[str, str]]":
    """Return [(filename, html)] — one file, or -part{i}of{n} siblings when
    the single file would breach the Telegram budget."""
    secs = [s for s in _sections(data) if s]
    single = _wrap(date, "\n".join(secs))
    if len(single.encode("utf-8")) <= budget:
        return [(f"oracle-audit-{date}.html", single)]
    # Split: governance first, then table chunks + details stay together per
    # pick-count halves until every part fits (bounded loop, never infinite).
    parts: "list[str]" = []
    cur = [secs[0]]
    cur_len = len(_wrap(date, secs[0], " (part ?)").encode("utf-8"))
    for s in secs[1:]:
        trial = _wrap(date, "\n".join(cur + [s]), " (part ?)")
        if len(trial.encode("utf-8")) > budget and cur:
            parts.append("\n".join(cur))
            cur, cur_len = [s], 0
        else:
            cur.append(s)
    if cur:
        parts.append("\n".join(cur))
    n = len(parts)
    return [
        (f"oracle-audit-{date}-part{i}of{n}.html", _wrap(date, body, f" (part {i} of {n})"))
        for i, body in enumerate(parts, 1)
    ]


def main(argv: "list[str]") -> int:
    date = argv[1] if len(argv) > 1 and not argv[1].startswith("--") else None
    budget = DEFAULT_BUDGET
    for a in argv[1:]:
        if a.startswith("--budget"):
            budget = int(a.split("=", 1)[1])
    srcs = sorted(AUDIT_DIR.glob("oracle-audit-*.json"))
    srcs = [p for p in srcs if "-diff" not in p.name and "-part" not in p.name]
    if date:
        srcs = [p for p in srcs if date in p.name]
    if not srcs:
        print(f"ERROR: no oracle-audit JSON for {date or 'any date'} in {AUDIT_DIR}")
        return 1
    src = srcs[-1]
    real_date = src.name.replace("oracle-audit-", "").replace(".json", "")
    data = json.loads(src.read_text(encoding="utf-8"))
    for name, html_text in render(data, real_date, budget):
        (AUDIT_DIR / name).write_text(html_text, encoding="utf-8")
        print(f"wrote {AUDIT_DIR / name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
