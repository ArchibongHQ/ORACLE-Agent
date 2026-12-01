"""Render the HTML 2 board (owner 2026-11-29): the story-market selection for every analysed fixture, with a plain-English
rationale and the numbers behind it. Input: story_board_<date>.json (tools/hfpts_story_board.py). Output: one
self-contained HTML file (inline CSS, no scripts, no network), small enough for a Telegram document.

CLI: python -m tools.render_story_board --board .tmp/oracle_engine/story_board_2026-11-29.json
                                       --out .tmp/reports/oracle-story-board-2026-11-29.html
Exit 0 and the path on stdout when written; exit 2 when the board has no selections (nothing is published stale).
"""
from __future__ import annotations

import argparse
import html
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

WAT = timedelta(hours=1)
CSS = """
:root{--bg:#f6f7f9;--card:#fff;--ink:#14181f;--mut:#5b6472;--line:#dfe3ea;--acc:#1b5fd1;--good:#157347;--warn:#a15c00;--lean:#6b7280}
@media (prefers-color-scheme:dark){:root{--bg:#0f1318;--card:#171c23;--ink:#e8ecf2;--mut:#9aa4b2;--line:#2a313b;--acc:#7aa7ff;--good:#52c28a;--warn:#e3a54a;--lean:#9aa4b2}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif}
.wrap{max-width:900px;margin:0 auto;padding:16px}
h1{font-size:22px;margin:4px 0}h2{font-size:18px;margin:26px 0 8px;border-bottom:2px solid var(--line);padding-bottom:4px}
.sub{color:var(--mut);font-size:13px}.kpis{display:flex;flex-wrap:wrap;gap:8px;margin:12px 0}
.kpi{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:6px 10px}.kpi b{display:block;font-size:18px}
.note{background:var(--card);border:1px solid var(--line);border-left:4px solid var(--acc);border-radius:6px;padding:10px 12px;margin:10px 0;font-size:14px}
nav a{display:inline-block;margin:2px 8px 2px 0;color:var(--acc);text-decoration:none;font-size:14px}
details.fx{background:var(--card);border:1px solid var(--line);border-radius:8px;margin:6px 0 6px 0}
details.fx>summary{cursor:pointer;list-style:none;padding:8px 10px;display:grid;grid-template-columns:34px 1fr;gap:2px 8px}
details.fx>summary::-webkit-details-marker{display:none}
.n{grid-row:span 3;font-weight:700;font-size:16px;color:var(--acc);text-align:right}
.l1{font-weight:600}.l2{color:var(--mut);font-size:13px}.l3{margin-top:2px}
.sel{font-weight:700}.odds{font-variant-numeric:tabular-nums}
.chip{display:inline-block;border-radius:10px;padding:0 8px;font-size:12px;border:1px solid var(--line);margin-right:4px}
.Strong{color:var(--good);border-color:var(--good)}.Medium{color:var(--warn);border-color:var(--warn)}.Lean{color:var(--lean)}
.body{padding:2px 12px 12px 52px;font-size:14px}.body p{margin:6px 0}
table.kd{border-collapse:collapse;font-size:13px;margin:6px 0}table.kd td{padding:2px 12px 2px 0;border-bottom:1px solid var(--line)}
table.kd td:first-child{color:var(--mut)}
.note.warn{border-left-color:var(--warn);color:var(--warn)}
.cav{color:var(--warn)}.tag{color:var(--mut);font-size:12px}
table.nos{border-collapse:collapse;width:100%;font-size:13px}table.nos td{padding:3px 8px 3px 0;border-bottom:1px solid var(--line);vertical-align:top}
@media (max-width:520px){.body{padding-left:14px}}
"""


def _e(x):
    return html.escape("" if x is None else str(x))


def _dt(iso):
    try:
        d = datetime.strptime(str(iso).replace("Z", "+0000"), "%Y-%m-%dT%H:%M:%S%z")
    except ValueError:
        return None
    return d.astimezone(timezone.utc)


def kickoff_text(iso):
    d = _dt(iso)
    if not d:
        return _e(iso)
    w = d + WAT
    return f"{w:%a %d %b} {w:%H:%M} WAT ({d:%H:%M} UTC)"


def _pct(x):
    return "n/a" if x is None else f"{100 * float(x):.0f}%"


def _ev(x):
    return "n/a" if x is None else f"{float(x):+.1f}%"


def _card(f, n, show_family=True):
    odds = "n/a" if f.get("odds") is None else f"{float(f['odds']):.2f}"
    gap = f.get("gap_pts")
    gap_txt = "" if gap is None else f" ({gap:+.1f} pts)"
    refund_txt = ("" if not f.get("p_refund") or f["p_refund"] < 0.005 else
                  f" Refund market: win {_pct(f.get('p_win'))}, stake back {_pct(f.get('p_refund'))}; our chance above "
                  f"is the win share with the refund set aside, and the win / draw / lose row below is the raw goal model before blending.")
    kd = "".join(f"<tr><td>{_e(k)}</td><td>{_e(v)}</td></tr>" for k, v in (f.get("key_data") or {}).items())
    ru = f.get("runner_up")
    cav = f.get("caveats") or []
    tags = f.get("slips") or []
    fam = f"<span class='chip'>{_e(f.get('family_label'))}</span>" if show_family else ""
    top = f"<span class='chip'>Top 40 #{f['top_rank']}</span>" if f.get("top_rank") else ""
    if f.get("rank_nonsenior") and not f.get("rank_overall"):   # owner 2026-11-30: ranked on their own
        rank_txt = f"Rank {_e(f['rank_nonsenior'])} of the women's, youth &amp; reserve picks. "
    else:
        rank_txt = (f"Rank {_e(f.get('rank_overall'))} overall"
                    f"{', ' + _e(f.get('rank_family')) + ' in ' + _e(f.get('family_label')) if f.get('rank_family') else ''}. ")
    return (
        f"<details class='fx'><summary><span class='n'>{n}</span>"
        f"<span class='l1'>{_e(f.get('home'))} v {_e(f.get('away'))}</span>"
        f"<span class='l2'>{_e(f.get('league'))} · {kickoff_text(f.get('kickoff_utc'))}</span>"
        f"<span class='l3'><span class='sel'>{_e(f.get('selection'))}</span> "
        f"<span class='odds'>@ {odds}</span> · {_e(f.get('market'))} · "
        f"<span class='chip {_e(f.get('band'))}'>{_e(f.get('band'))}</span>"
        f"<span class='chip'>{_e(f.get('story_label'))}</span>{fam}{top} · our chance {_pct(f.get('p_model'))}</span>"
        f"</summary><div class='body'>"
        f"<p>{_e(f.get('rationale'))}</p>"
        f"{'<p class=tag>Moved to the handicap from ' + _e(f['pivot_from']) + ' (Under / BTTS-No pivot).</p>' if f.get('pivot_from') else ''}"
        f"{'<p class=cav>' + _e(f['pivot_note']) + '</p>' if f.get('pivot_note') else ''}"
        f"<p class='tag'>Price check: break-even at this price {_pct(f.get('p_raw'))} (100 / odds, margin included); "
        f"market fair chance with the margin removed {_pct(f.get('p_price'))}; our chance {_pct(f.get('p_model'))}. "
        f"Edge vs the margin-free price{_e(gap_txt)}; expected return per 1 staked {_ev(f.get('ev_pct'))}.{_e(refund_txt)} {rank_txt}"
        f"Data tier {_e(f.get('data_tier'))}.</p>"
        f"{'<table class=kd>' + kd + '</table>' if kd else ''}"
        f"{'<p>Also supported: ' + _e(ru['selection']) + (' @ ' + format(ru['odds'], '.2f') if ru.get('odds') else '') + ' (' + _e(ru.get('story')) + ')</p>' if ru else ''}"
        f"{'<p class=cav>Watch: ' + _e('; '.join(cav)) + '</p>' if cav else ''}"
        f"{'<p class=tag>On slips: ' + _e(', '.join(tags)) + '</p>' if tags else ''}"
        f"</div></details>"
    )


def render(board):
    c = board.get("counts") or {}
    gen = _dt(board.get("generated_at"))
    gen_txt = f"{gen + WAT:%d %b %Y %H:%M} WAT" if gen else _e(board.get("generated_at"))
    parts = [
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>",
        "<meta name='viewport' content='width=device-width,initial-scale=1'>",
        f"<title>ORACLE story board {_e(board.get('date'))}</title><style>{CSS}</style></head><body><div class='wrap'>",
        f"<h1>ORACLE Board 2: story-to-market selections</h1><div class='sub'>{_e(board.get('date'))} · built {gen_txt} · "
        f"engine {_e(board.get('method_version'))}</div>",
        *(["<div class='note warn'><b>UNVERIFIED: the second engine did not check this board.</b></div>"]
          if board.get("unverified") else []),
        *[f"<div class='note warn'><b>COUNT MISMATCH:</b> {_e(w)}. Do not rely on the totals until this is resolved.</div>"
          for w in board.get("count_warnings") or []],
        "<div class='kpis'>",
        f"<div class='kpi'><b>{c.get('fixtures', 0)}</b>fixtures analysed</div>",
        f"<div class='kpi'><b>{c.get('selected', 0)}</b>with a selection</div>",
        f"<div class='kpi'><b>{c.get('top', 0)}</b>in the Top 40</div>",
        f"<div class='kpi'><b>{c.get('no_selection', 0)}</b>without a selection</div></div>",
        f"<div class='note'><b>How this board is ordered.</b> {_e(board.get('rank_text'))} "
        "<b>Strong</b> = in the top quarter of fixtures telling that story today, <b>Medium</b> = the middle, "
        "<b>Lean</b> = the quieter end. Odds are from the morning scrape; check the live price before you stake. "
        "Our chance is the engine's blended estimate, shown next to the chance the price implies; it does not decide the order.</div>",
        "<nav>",
    ]
    nav = ["<a href='#top'>Top 40</a>"] + [f"<a href='#f-{_e(f['family'])}'>{_e(f['label'])} ({f['count']})</a>"
                                          for f in board.get("families") or []] + (
        [f"<a href='#nonsenior'>Women's, youth &amp; reserve ({len(board['nonsenior'])})</a>"]
        if board.get("nonsenior") else []) + (
        ["<a href='#kept'>Under / BTTS-No kept</a>"] if board.get("pivot_kept") else []) + ["<a href='#none'>No selection</a>"]
    parts += nav + ["</nav>"]
    parts.append("<h2 id='top'>Top 40: the data speaks loudest</h2>")
    for i, f in enumerate(board.get("top") or [], 1):
        parts.append(_card(f, i))
    if not board.get("top"):
        parts.append("<p class='sub'>No fixture reached the Top 40 today.</p>")
    for fam in board.get("families") or []:
        parts.append(f"<h2 id='f-{_e(fam['family'])}'>{_e(fam['label'])} ({fam['count']})</h2>")
        for i, f in enumerate(fam["fixtures"], 1):
            parts.append(_card(f, i, show_family=False))
    ns = board.get("nonsenior") or []
    if ns:       # owner 2026-11-30: their own section and their own booked slip, never on a senior slip
        parts.append(f"<h2 id='nonsenior'>Women's, youth &amp; reserve ({len(ns)})</h2>"
                     "<p class='sub'>Women's, youth and reserve fixtures, analysed and selected exactly like the senior "
                     "ones and booked on their own slip (Women's, youth &amp; reserve), never on a senior slip.</p>")
        for i, f in enumerate(ns, 1):
            parts.append(_card(f, i))
    kept = board.get("pivot_kept") or []
    if kept:     # owner 2026-11-30: an Under / BTTS-No reaches a slip only with its reason shown here
        parts.append(f"<h2 id='kept'>Under / BTTS-No kept: no Asian handicap possible ({len(kept)})</h2>"
                     "<p class='sub'>The standing rule moves every Under and BTTS-No pick to the Asian handicap (or draw "
                     "no bet) of the side the data backs. These could not move; the reason is given for each.</p>"
                     "<table class='nos'>")
        for n in kept:
            odds = "" if n.get("odds") is None else f" @ {float(n['odds']):.2f}"
            parts.append(f"<tr><td>{_e(n.get('home'))} v {_e(n.get('away'))}<br><span class='sub'>{_e(n.get('league'))}"
                         f"</span></td><td><b>{_e(n.get('selection'))}</b>{_e(odds)}<br><span class='sub'>"
                         f"{_e(n.get('pivot_note'))}</span></td><td class='sub'>"
                         f"{_e(', '.join(n.get('slips') or []) or 'on no slip')}</td></tr>")
        parts.append("</table>")
    parts.append(f"<h2 id='none'>No selection ({c.get('no_selection', 0)})</h2>")
    groups = {}
    for n in board.get("no_selection") or []:
        groups.setdefault(n["group"], []).append(n)
    for g, lst in sorted(groups.items(), key=lambda kv: (kv[0] == "Already kicked off", kv[0])):
        parts.append(f"<h3>{_e(g)}: {len(lst)}</h3>")
        if g == "Already kicked off":
            parts.append("<p class='sub'>These had started before the run, so no pre-match selection is possible.</p>")
            continue
        parts.append("<table class='nos'>")
        for n in lst:
            parts.append(f"<tr><td>{_e(kickoff_text(n.get('kickoff_utc')))}</td><td>{_e(n.get('home'))} v {_e(n.get('away'))}"
                         f"<br><span class='sub'>{_e(n.get('league'))}</span></td><td class='sub'>{_e(n.get('reason'))}</td></tr>")
        parts.append("</table>")
    parts.append("</div></body></html>")
    return "".join(parts)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--board", required=True)
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    board = json.loads(Path(a.board).read_text(encoding="utf-8"))
    if not (board.get("counts") or {}).get("selected"):
        print("story board has no selections; nothing rendered", file=sys.stderr)
        return 2
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".html.tmp")
    tmp.write_text(render(board), encoding="utf-8")
    tmp.replace(out)
    print(str(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
