"""ORACLE fixture payload extractor (2026-09-22).

Reads the ORACLE/SportyBet HTML payload and emits one structured JSON record per
fixture: identity, competition, kickoff, venue, green/red flags, news, gap-fill
provenance, the complete odds ladder, and every granular stat block.
"""
import io, json, re, html

SRC = r"C:\Users\HP PC\Downloads\oracle-top39-bets-2026-09-22.html"
OUT = r"C:\Users\HP PC\Documents\ORACLE\oracle_fixtures_2026_09_22.json"


def strip_tags(x):
    return html.unescape(re.sub(r"<[^>]+>", "", x or "")).strip()


def grab_pre(block, key):
    pat = r'<summary>' + re.escape(key) + r'</summary><pre class="fr-extra-pre">(.*?)</pre>'
    m = re.search(pat, block, re.S)
    if not m:
        return None
    try:
        return json.loads(html.unescape(m.group(1)))
    except Exception:
        return {"_parse_error": html.unescape(m.group(1))[:400]}


def stat_rows(block):
    out = {}
    sm = re.search(r'<div class="fr-sample">([^<]*)</div>', block)
    if sm:
        out["sample"] = sm.group(1).strip()
    sec = re.search(r'<div class="fr-rawstats"><b>.*?</b>(.*?)</div><div class="fr-news"', block, re.S)
    if not sec:
        return out
    for row in re.findall(r'<div class="fr-rawstats-row">(.*?)</div>', sec.group(1), re.S):
        parts = re.split(r"</span>", row, maxsplit=1)
        if len(parts) == 2:
            k = strip_tags(parts[0]).rstrip(":").strip()
            v = html.unescape(re.sub(r"<[^>]+>", " ", parts[1])).strip()
            out[k] = re.sub(r"\s+", " ", v)
    return out
