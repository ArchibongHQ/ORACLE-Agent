import re
from oracle_extract import strip_tags


def engine_and_identity(main_blk, detail_blk):
    summ = re.search(r"<summary>(.*?)</summary>", main_blk, re.S)
    summ_html = summ.group(1) if summ else ""
    teams = strip_tags(re.sub(r"<span.*", "", summ_html, flags=re.S))
    tier = re.search(r'<span class="fr-tier">([^<]*)</span>', summ_html)
    metas = re.findall(r'<span class="fr-meta">([^<]*)</span>', summ_html)
    status = re.search(r'<span class="fr-status">([^<]*)</span>', summ_html)

    es = re.search(r"<summary>(.*?)</summary>", detail_blk, re.S)
    eng_html = es.group(1) if es else ""
    t2 = re.search(r'<span class="fr-tier">([^<]*)</span>', eng_html)
    st2 = re.search(r'<span class="fr-status">([^<]*)</span>', eng_html)
    engine = {
        "engine_tier": t2.group(1) if t2 else None,
        "engine_status": st2.group(1) if st2 else None,
        "flags": [strip_tags(x) for x in re.findall(r'<span class="fr-flag[^"]*">(.*?)</span>', detail_blk, re.S)],
    }
    ans = re.search(r'<div class="fr-answer">(.*?)</div>', detail_blk, re.S)
    engine["answer"] = strip_tags(ans.group(1)) if ans else None
    for key, cls in (("stake", "stake-note"), ("devil", "da-note"), ("gate", "gate-note"),
                     ("filler", "filler-note"), ("settle", "settle-note"), ("chain", "chain-note"),
                     ("occam", "occam-note"), ("comp", "comp-note")):
        mm = re.search(r'<div class="%s">(.*?)</div>' % cls, detail_blk, re.S)
        engine[key] = strip_tags(mm.group(1)) if mm else None
    ans_txt = engine["answer"] or ""
    lh = re.search(r"λH=([0-9.]+)", ans_txt)
    la = re.search(r"λA=([0-9.]+)", ans_txt)
    engine["engine_lambda_home"] = float(lh.group(1)) if lh else None
    engine["engine_lambda_away"] = float(la.group(1)) if la else None
    flags_join = " ".join(engine["flags"])
    mu = re.search(r"μ\s*([0-9.]+)", flags_join)
    engine["engine_mu"] = float(mu.group(1)) if mu else None
    lgm = re.search(r"league\s*([0-9.]+)", flags_join)
    engine["engine_league_mu"] = float(lgm.group(1)) if lgm else None
    lb = re.search(r"single-λ \(([^)]*)\)", ans_txt)
    engine["lambda_basis"] = lb.group(1) if lb else None

    news = [strip_tags(x) for x in re.findall(r'<div class="fr-news-row">(.*?)</div>', main_blk, re.S)]
    gaps = [strip_tags(x) for x in re.findall(r'<span class="fr-gap">(.*?)</span>', main_blk, re.S)]

    cov = re.search(r'<summary>Stats coverage \(([^)]*)\)</summary>(.*?)</details>', main_blk, re.S)
    coverage = {"count": cov.group(1) if cov else None,
                "present": [strip_tags(x) for x in re.findall(r'<span class="fr-gap">(.*?)</span>', cov.group(2))] if cov else []}
    granular = {}
    if cov:
        for g in re.findall(r'<span class="fr-gap">([^:<]*): <b>([^<]*)</b></span>', cov.group(2)):
            granular[g[0].strip()] = g[1].strip()
    coverage["granular"] = granular

    ident = {
        "teams": teams,
        "competition": tier.group(1) if tier else None,
        "kickoff": metas[0] if metas else None,
        "market_count": metas[1] if len(metas) > 1 else None,
        "status": status.group(1) if status else None,
    }
    return ident, engine, news, gaps, coverage
