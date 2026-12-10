"""Render the results & settlement board to one self-contained HTML file.

Input: results_board_<date>.json (tools/results_board.py). Output: .tmp/reports/oracle-results-board-<date>.html
Inline CSS only, no scripts, no network — a Telegram document that opens like a page on a phone.

CLI: python -m tools.render_results_board --board .tmp/oracle_engine/results_board_2026-12-05.json \
                                          --out .tmp/reports/oracle-results-board-2026-12-05.html
Exit 2 when the board has nothing to settle (no slips AND no legs): the worker then skips the send.
"""
from __future__ import annotations

import argparse
import html
import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

WAT = timedelta(hours=1)

CSS = """
:root{--bg:#f6f7f9;--card:#fff;--ink:#14181f;--mut:#5b6472;--line:#dfe3ea;--acc:#1b5fd1;
--good:#157347;--bad:#b42318;--warn:#a15c00;--neu:#6b7280}
@media (prefers-color-scheme:dark){:root{--bg:#0f1318;--card:#171c23;--ink:#e8ecf2;--mut:#9aa4b2;
--line:#2a313b;--acc:#7aa7ff;--good:#52c28a;--bad:#ff8a80;--warn:#e3a54a;--neu:#9aa4b2}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);
font:15px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
.wrap{max-width:1000px;margin:0 auto;padding:16px}
h1{font-size:22px;margin:4px 0}h2{font-size:18px;margin:26px 0 8px;border-bottom:2px solid var(--line);padding-bottom:4px}
h3{font-size:15px;margin:16px 0 6px}
.sub{color:var(--mut);font-size:13px}
.kpis{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:6px 10px;min-width:92px}
.kpi b{display:block;font-size:20px}.kpi.good b{color:var(--good)}.kpi.bad b{color:var(--bad)}
.note{background:var(--card);border:1px solid var(--line);border-left:4px solid var(--acc);border-radius:6px;
padding:10px 12px;margin:10px 0;font-size:14px}
.note.warn{border-left-color:var(--warn)}
nav a{display:inline-block;margin:2px 10px 2px 0;color:var(--acc);text-decoration:none;font-size:14px}
table{width:100%;border-collapse:collapse;font-size:13px;background:var(--card);
border:1px solid var(--line);border-radius:8px;overflow:hidden}
th{text-align:left;font-weight:600;color:var(--mut);font-size:12px;text-transform:uppercase;
letter-spacing:.03em;padding:7px 8px;border-bottom:1px solid var(--line);white-space:nowrap}
td{padding:6px 8px;border-bottom:1px solid var(--line);vertical-align:top}
tr:last-child td{border-bottom:0}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.w{color:var(--good);font-weight:700}.l{color:var(--bad);font-weight:700}.p{color:var(--neu);font-weight:600}
.h{color:var(--warn);font-weight:600}
.tag{display:inline-block;border:1px solid var(--line);border-radius:10px;padding:0 7px;font-size:11px;
color:var(--mut);margin-right:4px;white-space:nowrap}
.verdict{font-weight:800;letter-spacing:.02em}
.v-WON{color:var(--good)}.v-LOST{color:var(--bad)}.v-PENDING{color:var(--warn)}
details.slip{background:var(--card);border:1px solid var(--line);border-radius:8px;margin:8px 0}
details.slip>summary{cursor:pointer;list-style:none;padding:9px 11px;display:grid;
grid-template-columns:1fr auto;gap:2px 10px}
details.slip>summary::-webkit-details-marker{display:none}
.sl1{font-weight:700}.sl2{color:var(--mut);font-size:12px}
.sl3{grid-column:1/-1;font-size:13px}
.bar{display:flex;height:6px;border-radius:3px;overflow:hidden;margin-top:6px;background:var(--line)}
.bar i{display:block;height:100%}.bar .bw{background:var(--good)}.bar .bl{background:var(--bad)}
.bar .bp{background:var(--warn)}.bar .bn{background:var(--neu)}
.inside{padding:0 11px 10px}
.mini{width:100%;border:0;font-size:12.5px}.mini td{padding:4px 6px}.mini tr:nth-child(even) td{background:rgba(127,127,127,.05)}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:12px}
.card{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:10px 12px}
.card h3{margin-top:0}
.foot{color:var(--mut);font-size:12px;margin:26px 0 8px}
@media (max-width:560px){.wrap{padding:10px}table{font-size:12px}th,td{padding:5px 6px}}
"""


def _e(x):
    return html.escape("" if x is None else str(x))


def _dt(iso):
    try:
        return datetime.strptime(str(iso).replace("Z", "+0000"), "%Y-%m-%dT%H:%M:%S%z").astimezone(UTC)
    except (ValueError, TypeError):
        return None


def _ko(iso):
    d = _dt(iso)
    if not d:
        return "—"
    w = d + WAT
    return f"{w:%H:%M}"


def _odds(x):
    return "—" if x is None else f"{float(x):.2f}"


def _pct(x):
    return "—" if x is None else f"{x:.0f}%"


def _status(st):
    cls = {"win": "w", "loss": "l", "half-win": "h", "half-loss": "h", "push": "p"}.get(st, "p")
    label = {"win": "WON", "loss": "LOST", "half-win": "HALF WIN", "half-loss": "HALF LOSS",
             "push": "PUSH", "pending": "PENDING"}.get(st, str(st).upper())
    return f"<span class='{cls}'>{_e(label)}</span>"


def _bank(agg):
    """Won / lost / pending bar. Widths are shares of the leg count."""
    n = max(1, agg.get("legs") or 0)
    parts = []
    for key, cls in (("won", "bw"), ("lost", "bl"), ("push", "bp"), ("pending", "bn")):
        v = agg.get(key) or 0
        if v:
            parts.append(f"<i class='{cls}' style='width:{100.0 * v / n:.1f}%'></i>")
    return "<div class='bar'>" + "".join(parts) + "</div>"


def _legs_table(legs):
    rows = [("<table class='mini'><tr><th>KO</th><th>Fixture</th><th>Market / selection</th>"
             "<th class='n'>Odds</th><th class='n'>Score</th><th>Status</th></tr>")]
    for l in legs:
        why = f"<div class='sub'>{_e(l['why'])}</div>" if l.get("why") else ""
        rows.append(
            f"<tr><td class='sub'>{_ko(l.get('kickoff_utc'))}</td>"
            f"<td><b>{_e(l.get('fixture') or (str(l.get('home')) + ' v ' + str(l.get('away'))))}</b>"
            f"<div class='sub'>{_e(l.get('league'))}</div></td>"
            f"<td>{_e(l.get('market'))} — <b>{_e(l.get('selection'))}</b>"
            f"{(' (' + _e(l['specifier']) + ')') if l.get('specifier') else ''}</td>"
            f"<td class='n'>{_odds(l.get('odds'))}</td>"
            f"<td class='n'>{_e(l.get('score') or '—')}</td>"
            f"<td>{_status(l.get('status'))}{why}</td></tr>"
        )
    rows.append("</table>")
    return "".join(rows)


def _roi_cell(v):
    if v is None:
        return "<td class='n'>—</td>"
    cls = "w" if v >= 0 else "l"
    return f"<td class='n {cls}'>{v:+.1f}%</td>"


def _agg_table(title, rows, note="", show_roi=True):
    if not rows:
        return ""
    head = ("<table><tr><th>#</th><th>" + _e(title) + "</th><th class='n'>Legs</th><th class='n'>Won</th>"
            "<th class='n'>Lost</th><th class='n'>Pending</th><th class='n'>Hit</th>"
            + ("<th class='n'>Flat ROI</th>" if show_roi else "") + "<th></th></tr>")
    out = [head]
    for i, r in enumerate(rows, 1):
        name = r.get("name") or r.get("kind") or r.get("label") or "—"
        out.append(
            f"<tr><td class='sub'>{i}</td><td>{_e(name)}</td>"
            f"<td class='n'>{r.get('legs') or 0}</td><td class='n w'>{r.get('won') or 0}</td>"
            f"<td class='n l'>{r.get('lost') or 0}</td>"
            f"<td class='n p'>{r.get('pending') or 0}</td><td class='n'>{_pct(r.get('hit_pct'))}</td>"
            + (_roi_cell(r.get("roi_pct")) if show_roi else "")
            + "<td></td></tr>"
        )
    out.append("</table>")
    return "".join(out) + (f"<p class='sub'>{_e(note)}</p>" if note else "")


def render(board: dict) -> str:
    c = board.get("counts") or {}
    a = board.get("analysis") or {}
    built = _dt(board.get("built_at"))
    built_txt = f"{built + WAT:%d %b %Y %H:%M} WAT" if built else _e(board.get("built_at"))
    hit = c.get("hit_pct")
    roi = c.get("roi_pct")

    p = [
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width,initial-scale=1'>",
        f"<title>ORACLE results {_e(board.get('date'))}</title><style>{CSS}</style></head>",
        "<body><div class='wrap'>",
        "<h1>ORACLE results &amp; settlement</h1>",
        (f"<div class='sub'>{_e(board.get('date'))} · built {built_txt} · cut-off {_e(board.get('cutoff'))} · "
         f"board {_e(board.get('method_version'))}</div>"),
        "<div class='kpis'>",
        f"<div class='kpi good'><b>{c.get('slips_won', 0)}</b>slips won</div>",
        f"<div class='kpi bad'><b>{c.get('slips_lost', 0)}</b>slips lost</div>",
        f"<div class='kpi'><b>{c.get('slips_pending', 0)}</b>slips pending</div>",
        f"<div class='kpi'><b>{c.get('decided', 0)}</b>legs decided</div>",
        f"<div class='kpi good'><b>{_pct(hit)}</b>hit rate</div>",
        (f"<div class='kpi {'good' if (roi or 0) >= 0 else 'bad'}'><b>"
         f"{'—' if roi is None else f'{roi:+.1f}%'}</b>flat ROI</div>"),
        "</div>",
        ("<div class='note'><b>How to read this.</b> A leg is <span class='w'>WON</span> when the results feed "
         "settles it, <span class='l'>LOST</span> when it goes against us, <span class='h'>HALF</span> on an Asian "
         "line split, <span class='p'>PUSH</span> when the stake comes back. A slip is <b>WON</b> only when every "
         "leg settled and none lost; it is <b>LOST</b> the moment one leg loses; otherwise it is <b>PENDING</b>. "
         "Hit rate counts decided legs only — pending legs are never counted as losses.</div>"),
        ("<nav><a href='#slips'>Tier 1 · slips</a><a href='#fixtures'>Tier 2 · every fixture</a>"
         "<a href='#analysis'>Tier 3 · analysis</a><a href='#pending'>Pending</a></nav>"),
    ]

    # ---- Tier 1 ---------------------------------------------------------------------------
    p.append("<h2 id='slips'>Tier 1 · the slips</h2>")
    slips = board.get("slips") or []
    if slips:
        p.append("<table><tr><th>Verdict</th><th>Slip</th><th>Code</th><th class='n'>Legs</th>"
                 "<th class='n'>W–L</th><th class='n'>Pending</th><th class='n'>Hit</th>"
                 "<th class='n'>Total odds</th><th class='n'>1u return</th></tr>")
        for s in slips:
            ret = s.get("return_unit")
            detail = (f"{s.get('booked')} booked" + (f" of {s['planned']} planned" if s.get("planned") else "")
                      + (f" · {len(s['dropped'])} dropped" if s.get("dropped") else ""))
            p.append(
                f"<tr><td class='verdict v-{_e(s['verdict'])}'>{_e(s['verdict'])}</td>"
                f"<td><b>{_e(s.get('label'))}</b><div class='sub'>{_e(detail)}</div></td>"
                f"<td class='sub'>{_e(s.get('code') or '—')}</td>"
                f"<td class='n'>{s['legs']}</td>"
                f"<td class='n'><span class='w'>{s['won']}</span>–<span class='l'>{s['lost']}</span></td>"
                f"<td class='n p'>{s['pending']}</td><td class='n'>{_pct(s.get('hit_pct'))}</td>"
                f"<td class='n'>{_odds(s.get('total_odds'))}</td>"
                f"<td class='n {'w' if (ret or 0) > 0 else ''}'>{'✅ ' + format(ret, '.2f') + 'u' if ret else '—'}</td></tr>"
            )
        p.append("</table>")
        p.append("<h3>Leg by leg</h3>")
        for s in slips:
            p.append(
                f"<details class='slip'><summary><span class='sl1 v-{_e(s['verdict'])}'>{_e(s['verdict'])} · "
                f"{_e(s.get('label'))}</span>"
                f"<span class='n'>{_e(s.get('code') or '')}</span>"
                f"<span class='sl3'>{s['won']}W · {s['lost']}L · {s['pending']} pending · "
                f"{s['legs']} legs · total odds {_odds(s.get('total_odds'))}</span>"
                f"{_bank(s)}</summary><div class='inside'>"
                f"{_legs_table(s.get('leg_rows') or [])}</div></details>"
            )
    else:
        p.append("<p class='sub'>No booked slip found for this date.</p>")

    unbooked = board.get("unbooked") or []
    if unbooked:
        p.append("<h3>Priced but not booked</h3><p class='sub'>Slips the engine filled that the booker had no "
                 "code for. Graded the same way, never counted in the slip scoreboard above.</p>")
        p.append(_agg_table("Slip", unbooked, show_roi=False))

    # ---- Tier 2 ---------------------------------------------------------------------------
    fixtures = board.get("fixtures") or []
    n_fix = len({r.get("eventId") for r in fixtures})
    p.append(
        f"<h2 id='fixtures'>Tier 2 · every fixture with a selected market "
        f"({n_fix} fixtures, {len(fixtures)} market legs)</h2>"
    )
    p.append("<p class='sub'>One row per fixture and market. A leg on several slips appears once, with every "
             "slip it was on named. Sorted by league, then kick-off.</p>")
    if fixtures:
        p.append("<table><tr><th>KO</th><th>Fixture</th><th>Selected market</th><th class='n'>Odds</th>"
                 "<th class='n'>Score</th><th>Status</th><th>Slips</th></tr>")
        for r in fixtures:
            why = f"<div class='sub'>{_e(r['why'])}</div>" if r.get("why") and r["status"] == "pending" else ""
            slips_txt = ", ".join(r.get("slips") or []) or "—"
            p.append(
                f"<tr><td class='sub'>{_ko(r.get('kickoff_utc'))}</td>"
                f"<td><b>{_e(r.get('home'))} v {_e(r.get('away'))}</b>"
                f"<div class='sub'>{_e(r.get('league'))}</div></td>"
                f"<td>{_e(r.get('market'))} — <b>{_e(r.get('selection'))}</b>"
                f"{(' (' + _e(r['specifier']) + ')') if r.get('specifier') else ''}</td>"
                f"<td class='n'>{_odds(r.get('odds'))}</td>"
                f"<td class='n'>{_e(r.get('score') or '—')}</td>"
                f"<td>{_status(r.get('status'))}{why}</td>"
                f"<td class='sub'>{_e(slips_txt)}</td></tr>"
            )
        p.append("</table>")

    # ---- Tier 3 ---------------------------------------------------------------------------
    p.append("<h2 id='analysis'>Tier 3 · the analysis</h2>")
    p.append("<h3>By market family</h3>")
    p.append(_agg_table("Family", a.get("by_family") or []))
    p.append("<h3>By market</h3>")
    p.append(_agg_table("Market", a.get("by_market") or []))
    p.append("<h3>By league</h3>")
    p.append(_agg_table("League", a.get("by_league") or [], note="Leagues with fewer than 3 legs are left out so "
                                                              "a single lucky pick cannot top the table."))
    p.append("<h3>Senior vs junior</h3>")
    p.append(_agg_table("Squad", a.get("by_audience") or []))
    p.append("<h3>By price band</h3>")
    p.append(_agg_table("Odds", a.get("by_price_band") or []))

    bw = a.get("best_wins") or []
    wl = a.get("worst_losses") or []
    if bw or wl:
        p.append("<div class='grid'>")
        if bw:
            p.append("<div class='card'><h3>Biggest wins</h3><table class='mini'><tr><th>Pick</th><th class='n'>Odds</th>"
                     "<th class='n'>Score</th></tr>" + "".join(
                         f"<tr><td>{_e(r['fixture'])}<div class='sub'>{_e(r.get('market'))} — {_e(r.get('selection'))}</div></td>"
                         f"<td class='n'>{_odds(r.get('odds'))}</td><td class='n'>{_e(r.get('score'))}</td></tr>"
                         for r in bw) + "</table></div>")
        if wl:
            p.append("<div class='card'><h3>Biggest misses</h3><table class='mini'><tr><th>Pick</th><th class='n'>Odds</th>"
                     "<th class='n'>Score</th></tr>" + "".join(
                         f"<tr><td>{_e(r['fixture'])}<div class='sub'>{_e(r.get('market'))} — {_e(r.get('selection'))}</div></td>"
                         f"<td class='n'>{_odds(r.get('odds'))}</td><td class='n'>{_e(r.get('score'))}</td></tr>"
                         for r in wl) + "</table></div>")
        p.append("</div>")

    # ---- Pending --------------------------------------------------------------------------
    pend = board.get("pending") or []
    p.append(f"<h2 id='pending'>Still pending ({len(pend)})</h2>")
    if pend:
        p.append("<p class='sub'>Not guessed, not counted as losses. The reason each one is still open:</p>")
        p.append("<table><tr><th>Fixture</th><th>Market</th><th class='n'>Odds</th><th>Why</th></tr>")
        for r in pend:
            p.append(f"<tr><td><b>{_e(r.get('fixture'))}</b><div class='sub'>{_e(r.get('league'))}</div></td>"
                     f"<td>{_e(r.get('market'))} — {_e(r.get('selection'))}</td>"
                     f"<td class='n'>{_odds(r.get('odds'))}</td><td class='sub'>{_e(r.get('why'))}</td></tr>")
        p.append("</table>")
        why = a.get("pending_why") or {}
        if why:
            p.append("<p class='sub'>" + " · ".join(f"{_e(k)}: {v}" for k, v in
                                                    sorted(why.items(), key=lambda kv: -kv[1])) + "</p>")
    else:
        p.append("<p class='sub'>Every leg on the board is settled.</p>")

    p.append(f"<div class='foot'>Built by ORACLE from the day's booking file, priced candidates and the results "
             f"feed. Grading: tools/settlement/book_as_grade.py — the same grader the backtests use. "
             f"Board {_e(board.get('schema'))} · {_e(board.get('date'))}.</div>")
    p.append("</div></body></html>")
    return "".join(p)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--board", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    try:
        board = json.loads(Path(a.board).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        print(f"[render_results_board] cannot read {a.board}: {e}", file=sys.stderr)
        return 2
    c = board.get("counts") or {}
    if not c.get("legs"):
        print("[render_results_board] no slips or legs to settle — nothing published", file=sys.stderr)
        return 2
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(board), encoding="utf-8")
    print(str(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
