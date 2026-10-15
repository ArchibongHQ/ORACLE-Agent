"""[2026-10-14 E11-panels] Python twin of the G2 group corpus replay.

Re-derives every frozen-corpus book line's divergence group with the Python
ports (``report.league_family`` / ``report.market_class``) and asserts
equality with the frozen contract
(``packages/engine/test/fixtures/divergence_groups.json``), which the TS side
(``packages/engine/test/divergenceGroupsCorpusReplay.test.ts``) generated from
its production classifiers. A TS/Python disagreement is a bug in one of them.

Grammars mirror ``packages/engine/test/analysis/loadEvidCorpus.ts`` exactly:
index rows ``id | league | KO | status | markets | BLEN`` (header skipped);
price sections ``==== <fixtureId> ====`` (non-``fxr-`` sections skipped);
price lines ``<market> [[group]] [(params)] - <outs>`` (unparseable lines
skipped, same as TS). Order is file order across prices_sel, prices_sel2,
owner_prices. marketType is absent from the corpus, so both sides classify
from the label (``market_class(None, text)``).

    python -m pytest tools/oracle_engine/test_divergence_groups_corpus.py -q
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from tools.oracle_engine import report

ROOT = Path(__file__).resolve().parents[2]
EVID = ROOT / "packages" / "engine" / "test" / "fixtures" / "evid"
CONTRACT = ROOT / "packages" / "engine" / "test" / "fixtures" / "divergence_groups.json"

_SECTION = re.compile(r"^====\s*(.+?)\s*====$")
_PRICE = re.compile(
    r"^(?P<market>.+?)(?:\s+\[(?P<group>[^\]]+)\])?"
    r"(?:\s+\((?P<params>[^)]*)\))?\s+-\s+(?P<outs>.+)$"
)
_FXR = re.compile(r"^fxr-")
_HEADER = re.compile(r"^id\s*\|")


def _leagues() -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in (EVID / "index.txt").read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or _HEADER.match(line):
            continue
        cells = [c.strip() for c in line.split(" | ")]
        if len(cells) < 6 or not cells[0]:
            continue
        out[cells[0]] = cells[1]
    return out


def _lines() -> list[dict]:
    leagues = _leagues()
    rows: list[dict] = []
    for name in ("prices_sel.txt", "prices_sel2.txt", "owner_prices.txt"):
        fixture: str | None = None
        for raw in (EVID / name).read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            sec = _SECTION.match(line)
            if sec:
                word = (sec.group(1) or "").strip()
                fixture = word if _FXR.match(word) else None
                continue
            if fixture is None or line == "":
                continue
            m = _PRICE.match(line)
            if not m:
                continue
            market = (m.group("market") or "").strip()
            league = leagues.get(fixture, "")
            label = market
            rows.append({
                "fixtureId": fixture,
                "market": market,
                "league": league,
                "marketClass": report.market_class(None, market),
                "leagueFamily": report.league_family(league),
                "label": label,
            })
    return rows


def test_corpus_group_parity_with_ts_contract() -> None:
    contract = json.loads(CONTRACT.read_text(encoding="utf-8"))["lines"]
    mine = _lines()
    assert len(mine) == len(contract), (
        f"coverage drift: parsed {len(mine)} corpus lines vs {len(contract)} contract lines"
    )
    assert mine == contract
