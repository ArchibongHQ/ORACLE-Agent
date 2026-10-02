"""Per-league x market-family reliability curves from the settled ledger.

WHY THIS EXISTS
---------------
The 2026-10-01 owner flip-on (commit 16a8fc3) turned on seven gated improvements
with NO per-flag ledger evidence recorded. This tool is the cheapest honest
answer to "which cells do we actually have evidence about": it takes the settled
ledger and reports, per league x market family, how the model's claimed
probability compares with what actually happened.

It is a MEASUREMENT tool, not a promotion gate. Nothing here promotes anything.

REUSE, NOT RE-IMPLEMENTATION
----------------------------
Every aggregate is borrowed from `tools/oracle_audit/settlement.py`, which
documents the ledger row schema in its own header:

    date, fixture|home+away, league, market(+marketId/selection),
    odds_publish, model_prob, devig_prob, ev, corr, result in {W,L,P,V,U},
    profit (W: odds-1, L: -1, P/V: 0, U: None), susp_key, closing_odds.

Borrowed from settlement.py: `load_rows` (both ledger files), `settled` (the
W/L filter), `summary` (n/w/hit/net/roi — the exact flat-stake arithmetic used
by the audit report), `by_market` (the canonical market-family classifier —
it is a closure inside `by_market`, so it is reused by calling `by_market` on a
single row rather than by copying the mapping), plus `by_corr`,
`by_odds_band`, `draw_bias` and `calibration` for the supporting cuts.

The ONE quantity added here that `summary()` does not carry is the per-cell mean
`model_prob`; it is computed with the same arithmetic as `settlement.calibration`
(mean of the parseable `model_prob` values) and the count of rows that carried
one is published alongside it, so a mean over 3 of 12 rows can never be mistaken
for a mean over 12.

CELL SCHEMA (one row per league x family, materialised only where settled rows exist)
    league, family          — the two grouping keys
    n, w                    — settled rows, wins           (settlement.summary)
    hit                     — realised hit rate            (settlement.summary)
    roi                     — FLAT-STAKE ROI: net/n, 1 unit per row (settlement.summary)
    net                     — flat-stake net units         (settlement.summary)
    mean_model_prob         — mean stamped model probability, or None
    model_prob_n            — rows that carried a parseable model_prob
    gap_pp                  — (mean_model_prob - hit) * 100, or None
    status                  — "ok" | "insufficient"

GAP SIGN CONVENTION (locked by test_gap_sign_convention)
--------------------------------------------------------
    POSITIVE gap_pp  =>  the model OVER-states the outcome (claims a higher
                        probability than the realised hit rate).
    NEGATIVE gap_pp  =>  the model UNDER-states the outcome.
    gap_pp == 0      =>  no measurable over/under-statement in that cell.

This is the same convention as `settlement.calibration`'s `gap_pp` and as
`settlement.draw_bias`'s "positive gap = model overprices draws", so a number
read here can be compared with a number read there without translation.

RULES THIS GENERATOR WILL NOT BREAK
-----------------------------------
1. A cell with n < MIN_N (10) is labelled "insufficient" and STAYS VISIBLE in
   the table. It is never dropped, never merged into a neighbouring league or
   family, and never pooled up to clear the bar. A thin cell that disappears is
   indistinguishable from a thin cell that was never examined.
2. No league x family combination is invented. A cell exists if and only if at
   least one settled row falls in it. The empty cross-product is never
   materialised, because a fabricated zero reads as "measured, no edge" when it
   actually means "never measured".
3. The same markdown goes to the file and to stdout — one artefact, two sinks,
   so what the owner reads in CI is exactly what was committed.

USAGE
-----
    python tools/reliability_curves.py
    python tools/reliability_curves.py --out docs/evidence/RELIABILITY_2026-10-02.md
"""
from __future__ import annotations

import argparse
import sys
from datetime import date as _date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.oracle_audit import settlement  # noqa: E402

# A cell below this many settled rows is reported but labelled insufficient.
MIN_N = 10

GAP_SIGN_NOTE = (
    "**Positive gap = the model OVER-states the outcome** (mean stamped "
    "probability above the realised hit rate); negative = UNDER-states; "
    "zero = no measurable over/under-statement."
)

# The seven flags flipped live by owner override in 16a8fc3. Each has a proof
# block; none of them has evidence yet. See PROMOTION_CHECKLIST.md's bar.
PROMOTION_LINKS = [
    ("ORACLE_CROWN_OBJECTIVE=ev", "PROMOTION_CROWN_EV.md",
     "per-fixture crown ranks by EV instead of weighted support"),
    ("ORACLE_DEVIG_METHOD=shin", "PROMOTION_DEVIG_SHIN.md",
     "Shin de-vig pinned as the module-level default"),
    ("ORACLE_DRAW_VALUE=on", "PROMOTION_DRAW_VALUE.md",
     "draw legs may now be priced for value past G2"),
    ("ORACLE_PYTHON_ENGINE=on", "PROMOTION_PYTHON_ENGINE.md",
     "canonical Python engine's board feeds the slate merge"),
    ("ORACLE_V3_REFEREE_CARDS=on", "PROMOTION_REFEREE_CARDS.md",
     "referee cards-rate nudges the live cards mean"),
    ("ORACLE_CALIBRATION_LEDGER=on", "PROMOTION_CALIBRATION.md",
     "calibFactor/isotonic read side stamps the engine live"),
    ("ORACLE_USE_SKELLAM=on (useSkellam)", "PROMOTION_SKELLAM.md",
     "Skellam cross-check blends 20% when the models agree"),
]


# ── cell construction ────────────────────────────────────────────────────────

def family_of(row: dict) -> str:
    """Market-family label for ONE row, via settlement.by_market.

    `by_market` owns the canonical family mapping (DNB/DC/FH/SH/BTTS/O1.5/O2.5/
    Other Over/Other) as a closure. Reusing it through a single-row call is the
    only way to get the exact same key without editing settlement.py or copying
    the table — and a copied table would drift silently.
    """
    keys = list(settlement.by_market([row]).keys())
    return keys[0] if keys else "Other"


def _mean_model_prob(rows: list[dict]) -> tuple[float | None, int]:
    """(mean stamped model_prob, rows that carried a parseable one).

    Same arithmetic as settlement.calibration's `mean_claim`. Returns (None, 0)
    when nothing is parseable so the cell reports "no claim recorded" instead of
    a fabricated 0.0 that would read as a confident wrong claim.
    """
    vals: list[float] = []
    for r in rows:
        if r.get("model_prob") is None:
            continue
        try:
            vals.append(float(r["model_prob"]))
        except (TypeError, ValueError):
            continue
    if not vals:
        return None, 0
    return sum(vals) / len(vals), len(vals)


def cell(rows: list[dict]) -> dict:
    """Build one league x family cell from its settled rows.

    n/w/hit/net/roi come straight from settlement.summary — the audit's own
    flat-stake arithmetic — so a number here equals the number in the audit
    report for the same rows.
    """
    s = settlement.summary(rows)
    n = s["n"]
    mean_p, p_n = _mean_model_prob(rows)
    hit = s["hit"] if n else None
    roi = s["roi"] if n else None
    gap = round((mean_p - hit) * 100, 1) if (mean_p is not None and hit is not None) else None
    insufficient = n < MIN_N
    return {
        "n": n,
        "w": s["w"],
        "hit": hit,
        "net": s["net"],
        "roi": roi,
        "mean_model_prob": None if mean_p is None else round(mean_p, 4),
        "model_prob_n": p_n,
        "gap_pp": gap,
        "status": "insufficient" if insufficient else "ok",
    }


def league_family_cells(rows: list[dict] | None = None) -> dict[tuple[str, str], dict]:
    """Cross-tab the SETTLED rows by (league, market family).

    Only cells with at least one settled row exist — see rule 2 in the header.
    """
    groups: dict[tuple[str, str], list[dict]] = {}
    for r in settlement.settled(rows):
        key = (str(r.get("league") or "?"), family_of(r))
        groups.setdefault(key, []).append(r)
    return {k: cell(v) for k, v in sorted(groups.items())}


# ── formatting ───────────────────────────────────────────────────────────────

def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x * 100:.1f}%"


def _pp(x: float | None) -> str:
    """Signed percentage-point string. ASCII '+'/'-' so the sign survives any
    markdown renderer and any diff."""
    if x is None:
        return "n/a"
    return f"+{x:.1f}" if x > 0 else f"{x:.1f}"


def _num(x: float | None, dp: int) -> str:
    return "n/a" if x is None else f"{x:.{dp}f}"


# ── rendering ────────────────────────────────────────────────────────────────

def _index_paragraph() -> str:
    """One paragraph linking all seven promotion proof blocks.

    Generated (not hand-written) so regenerating the report can never silently
    drop a flag that has been flipped since the last run.
    """
    links = ", ".join(
        f"[{env}]({fname}) ({desc})" for env, fname, desc in PROMOTION_LINKS
    )
    return (
        "**Promotion proof index.** Seven flags were turned live by owner override "
        "in commit `16a8fc3` (2026-10-01) with no per-flag ledger evidence recorded "
        "at the time. Each one now has a proof block stating a falsifiable "
        "hypothesis, a CLV/RPS primary metric (never ROI alone), the house "
        "acceptance rule fixed up front, an honest read of current data status, a "
        "PASS/FAIL verdict and an instant-rollback env value: " + links +
        ". Every one of those seven verdicts currently reads "
        "**PENDING - insufficient data**. The tables below do not change that; "
        "they measure what the settled ledger can currently support, and on "
        "today's ledger it is very little."
    )


def render(rows: list[dict] | None = None, report_date: str | None = None) -> str:
    """Full markdown report. Same string is written to --out and printed."""
    report_date = report_date or _date.today().isoformat()
    all_rows = settlement.load_rows() if rows is None else rows
    s = settlement.settled(all_rows)
    cells = league_family_cells(all_rows)

    leagues = sorted({k[0] for k in cells})
    families = sorted({k[1] for k in cells})
    ok = [k for k, c in cells.items() if c["status"] == "ok"]
    thin = [k for k, c in cells.items() if c["status"] == "insufficient"]

    L: list[str] = []
    L.append(f"# Reliability curves - league x market family ({report_date})")
    L.append("")
    L.append(_index_paragraph())
    L.append("")
    L.append("Generated by `tools/reliability_curves.py`. Every figure below is "
             "derived from the settled ledger via `tools/oracle_audit/settlement.py`; "
             "no figure here promotes, disables or re-enables anything.")
    L.append("")

    # ── what a cell means ────────────────────────────────────────────────────
    L.append("## What each cell measures")
    L.append("")
    L.append("| Column | Meaning |")
    L.append("|---|---|")
    L.append("| n | settled rows in the cell (result W or L; U/P/V excluded) |")
    L.append("| Hit | realised win rate, `w / n` |")
    L.append("| Flat-stake ROI | `net / n` with ONE unit staked on every row "
             "(W: `odds_publish - 1`, L: `-1`) — no Kelly, no compounding |")
    L.append("| Mean model p | mean stamped `model_prob` over the rows that "
             "carried a parseable one |")
    L.append("| p rows | how many of the n rows actually carried a `model_prob` — "
             "read this before Mean model p |")
    L.append(f"| Gap (pp) | `(Mean model p - Hit) x 100`. {GAP_SIGN_NOTE} |")
    L.append(f"| Status | `ok` (n >= {MIN_N}) or `insufficient` (n < {MIN_N}) |")
    L.append("")
    L.append("## Rules this report will not break")
    L.append("")
    L.append(f"1. A cell with n < {MIN_N} is labelled **insufficient** and stays "
             f"visible. It is never dropped, never merged into a neighbouring "
             f"league or family, and never pooled to clear the bar. A thin cell "
             f"that vanishes is indistinguishable from one nobody looked at.")
    L.append("2. No league x family combination is invented. A cell exists only if "
             "at least one settled row falls in it; the empty cross-product is "
             "never materialised, because a fabricated zero reads as 'measured, "
             "no edge' when it means 'never measured'.")
    L.append(f"3. Gap sign is fixed: {GAP_SIGN_NOTE}")
    L.append("")

    # ── ledger status ────────────────────────────────────────────────────────
    L.append("## Ledger status")
    L.append("")
    L.append(f"- Ledger files read (per `settlement.FILES`): "
             f"{len(settlement.FILES)} configured.")
    L.append(f"- Rows loaded: **{len(all_rows)}**")
    L.append(f"- Settled rows (W/L): **{len(s)}**")
    L.append(f"- Unsettled/unknown-result rows excluded: {len(all_rows) - len(s)}")
    dates = sorted({str(r.get("date")) for r in s if r.get("date")})
    L.append(f"- Distinct settled dates: **{len(dates)}**"
             + (f" ({', '.join(dates)})" if dates else ""))
    L.append(f"- Cells materialised: **{len(cells)}** "
             f"({len(ok)} qualifying, {len(thin)} insufficient) across "
             f"{len(leagues)} league(s) x {len(families)} family/familes observed.")
    L.append("")

    # ── the cross-tab ────────────────────────────────────────────────────────
    L.append("## League x family cells")
    L.append("")
    if not cells:
        L.append("*No settled rows in the ledger — the table below is the column "
                 "contract with no data rows. Nothing is measured and nothing "
                 "is claimed.*")
        L.append("")
    # The header is printed unconditionally, including for an empty ledger: a
    # report that silently drops the table reads as "no data shape exists yet",
    # which is a different claim from "no rows yet".
    L.append("| League | Family | n | Hit | Flat-stake ROI | Mean model p "
             "| p rows | Gap (pp) | Status |")
    L.append("|---|---|---:|---:|---:|---:|---:|---:|---|")
    for (league, family), c in sorted(cells.items()):
        L.append(
            f"| {league} | {family} | {c['n']} | {_pct(c['hit'])} "
            f"| {_pct(c['roi'])} | {_num(c['mean_model_prob'], 3)} "
            f"| {c['model_prob_n']}/{c['n']} | {_pp(c['gap_pp'])} "
            f"| {c['status']} |"
        )
    L.append("")
    if thin:
        L.append(f"{len(thin)} of {len(cells)} cells are labelled "
                 f"**insufficient** (n < {MIN_N}). Their figures are printed "
                 f"for completeness and are NOT evidence: at this n a single "
                 f"flip moves the hit rate by tens of points.")
        L.append("")

    # ── supporting cuts, all borrowed from settlement.py ─────────────────────
    L.append("## Supporting cuts (all reused from `tools/oracle_audit/settlement.py`)")
    L.append("")
    ov = settlement.summary(all_rows)
    L.append("### Overall settled")
    L.append("")
    L.append(f"- {ov['w']}/{ov['n']} hit, net {ov['net']} units, flat-stake ROI "
             f"{_pct(ov['roi'])}")
    L.append("")
    L.append("### By corr band")
    L.append("")
    for k, v in settlement.by_corr(all_rows).items():
        L.append(f"- corr {k}: {v['w']}/{v['n']} hit={_pct(v['hit'])} roi={_pct(v['roi'])}")
    L.append("")
    L.append("### By market family (all leagues pooled)")
    L.append("")
    for k, v in settlement.by_market(all_rows).items():
        L.append(f"- {k}: {v['w']}/{v['n']} hit={_pct(v['hit'])} roi={_pct(v['roi'])}")
    L.append("")
    L.append("### By odds band (own-book favourite-longshot check)")
    L.append("")
    for k, v in settlement.by_odds_band(all_rows).items():
        L.append(f"- {k}: {v['w']}/{v['n']} hit={_pct(v['hit'])} roi={_pct(v['roi'])}")
    L.append("")
    db = settlement.draw_bias(all_rows)
    L.append("### Draw bias (own ledger)")
    L.append("")
    L.append(f"- settled={db['n']} realised draw share={_pct(db['draw_share'])} "
             f"mean model draw prob={db['mean_model_draw_prob']} "
             f"draw-cover rows={db['cover_n']} cover hit={db['cover_hit']}")
    L.append("")
    L.append("### Calibration bins (mean claim vs actual)")
    L.append("")
    bins = settlement.calibration(all_rows)
    if bins:
        for b in bins:
            L.append(f"- {b['bin']}: n={b['n']} claim={b['mean_claim']} "
                     f"actual={b['actual']} gap={b['gap_pp']}pp "
                     f"({_gap_word(b['gap_pp'])})")
    else:
        L.append("- no rows carried a parseable `model_prob`; no bins.")
    L.append("")
    L.append("## What this report does not do")
    L.append("")
    L.append("- It does not promote or demote a flag. `docs/PROMOTION_CHECKLIST.md`'s "
             "bar (CLV/RPS, not ROI, with the minimum detectable effect and a "
             "one-sided CI stated up front) is the only route, and none of the "
             "seven proof blocks has cleared it.")
    L.append("- It does not treat a positive or negative gap as an instruction. "
             "A gap is a measurement; correcting it requires the calibration "
             "ledger to have accrued, which it has not.")
    L.append("- It does not read RPS or CLV. This ledger carries published odds "
             "and profit, not closing odds on every row, so CLV is not computable "
             "for most of it and RPS is not computable at all. That is a further "
             "reason the seven proof blocks read PENDING.")
    return "\n".join(L) + "\n"


def _gap_word(gap_pp: float | None) -> str:
    if gap_pp is None:
        return "no claim"
    if gap_pp > 0:
        return "model OVER-states"
    if gap_pp < 0:
        return "model UNDER-states"
    return "on the nose"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Per-league x market-family reliability curves from the settled ledger."
    )
    ap.add_argument("--out", default=None,
                    help=f"Markdown output path (default: docs/evidence/RELIABILITY_{_date.today().isoformat()}.md)")
    args = ap.parse_args(argv)

    report_date = _date.today().isoformat()
    out = Path(args.out) if args.out else ROOT / "docs" / "evidence" / f"RELIABILITY_{report_date}.md"
    text = render(report_date=report_date)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    # Same artefact, both sinks: what CI prints is what was committed.
    sys.stdout.write(text)
    print(f"[reliability-curves] wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
