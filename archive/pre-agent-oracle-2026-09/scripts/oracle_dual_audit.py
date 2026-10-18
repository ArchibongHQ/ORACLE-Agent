"""Phase 5 dual-board audit (v4.1): extract the page's own Strength Index +
reserves from the HTML slate into JSON for same-results grading.

Usage: python scripts/oracle_dual_audit.py [HTML_PATH]
Output: scripts/oracle_page_board_<date>.json

The page board and the independent board are graded on ONE official results
feed afterwards; unknowns void, conflicts resolve by official source only.
"""
from __future__ import annotations

import html as htmllib
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _clean(x: str) -> str:
    return re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", x or ""))).strip()


def main(argv: list[str]) -> int:
    src = Path(argv[1]) if len(argv) > 1 else Path(r"C:\Users\HP PC\Downloads\oracle-top39-bets-2026-09-29.html")
    t = src.read_text(encoding="utf-8", errors="ignore")
    m = re.search(r"Top-50 Value Picks[^0-9]*(\d{4}-\d{2}-\d{2})", t)
    if m:
        date = m.group(1)
    else:
        # [2026-10-03] The old pattern above matched NOTHING. The report's <h1>
        # is now "ORACLE Daily Picks (9/39)" and its <title> carries the date;
        # neither "Top-50" nor "Value Picks" appears anywhere in the document any
        # more. So this audit was silently extracting "unknown-date" on every
        # report since the overhaul — a parser that matches nothing is worse than
        # one that fails loudly, because it reports a clean-looking result.
        # Prefer the canonical <title>, keep the legacy pattern as a fallback so
        # older reports still parse, and make a total failure VISIBLE.
        m2 = re.search(r"<title>[^<]*?(\d{4}-\d{2}-\d{2})[^<]*</title>", t, re.I)
        if m2:
            date = m2.group(1)
        else:
            date = "unknown-date"
            print(
                "[dual-audit] WARNING: no report date found in <title> or the "
                "legacy heading. Every downstream row will be stamped "
                "'unknown-date'. Re-check the renderer's <title>.",
                file=sys.stderr,
            )

    # Strength Index rows: tp-rank N + tp-fx + tp-mkt (with Conf span) + tp-dqs + stake + odds
    pat = re.compile(
        r'<td class="tp-rank">(\d+)</td>\s*<td class="tp-fx">(.*?)</td>\s*'
        r'<td class="tp-mkt">(.*?)</td>\s*<td class="tp-dqs">(.*?)</td>\s*'
        r'<td class="tp-odds">(.*?)</td>\s*<td class="tp-odds">(.*?)</td>', re.S)
    board = []
    for rank, fx, mkt, dqs, stake, odds in pat.findall(t):
        mkt_txt = _clean(mkt)
        conf = re.search(r"Conf\s+([ABC])", mkt_txt)
        board.append({
            "rank": int(rank), "fixture": _clean(fx),
            "market": re.sub(r"\s*Conf\s+[ABC]\s*", "", mkt_txt).strip(),
            "conf": conf.group(1) if conf else None,
            "dqs": _clean(dqs), "stake_pct": _clean(stake), "odds": _clean(odds),
            "section": "strength-index",
        })
    # reserves #40+: tp-rank #N + tp-fx(+league span) + tp-mkt + tp-odds + tp-prob + tp-ev + tp-dqs
    pat2 = re.compile(
        r'<td class="tp-rank">#(\d+)</td>\s*<td class="tp-fx">(.*?)</td>\s*'
        r'<td class="tp-mkt">(.*?)</td>\s*<td class="tp-odds">(.*?)</td>\s*'
        r'<td class="tp-prob">(.*?)</td>\s*<td class="tp-ev[^"]*">(.*?)</td>\s*'
        r'<td class="tp-dqs">(.*?)</td>', re.S)
    for rank, fx, mkt, odds, prob, ev, dqs in pat2.findall(t):
        fx_txt = _clean(fx)
        board.append({
            "rank": int(rank), "fixture": fx_txt, "market": _clean(mkt),
            "conf": None, "dqs": _clean(dqs), "stake_pct": None,
            "odds": _clean(odds), "model_prob": _clean(prob), "ev": _clean(ev),
            "section": "reserves",
        })
    board.sort(key=lambda r: r["rank"])
    dc12 = [r for r in board if "DOUBLE CHANCE 12" in r["market"].upper()]
    h2dc = [r for r in board if "2ND HALF DC" in r["market"].upper()]
    out = {
        "date": date, "source": str(src), "n": len(board),
        "dc12_count": len(dc12),
        "dc12_dqs1": sum(1 for r in dc12 if r["dqs"] == "1"),
        "half_dc_count": len(h2dc),
        "conf_mix": {c: sum(1 for r in board if r["conf"] == c) for c in ("A", "B", "C")},
        "rows": board,
    }
    dest = ROOT / "scripts" / f"oracle_page_board_{date}.json"
    dest.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"page board rows: {len(board)} (DC12={len(dc12)}, DQS1-DC12={out['dc12_dqs1']}, 2H-DC={len(h2dc)})")
    print(f"conf mix: {out['conf_mix']}")
    print(f"wrote {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
