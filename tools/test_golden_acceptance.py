"""[2026-10-02 - ORACLE overhaul P0/G3] Golden-replay acceptance oracle.

Runs the INDEPENDENT reference model over the frozen 2026-10-02 sidecar
(`docs/evidence/golden/2026-10-02/reference_model.py`, committed with the plan)
and scores the replay board produced by `pnpm replay:golden` against it.

This is the measuring instrument for every later phase. It never re-derives the
model's opinion from ORACLE's own maths: "better" means the board moved toward
an oracle written by someone else, on the same inputs.

    python -m pytest tools/test_golden_acceptance.py -q

Acceptance numbers (plan §1.3 / §7):
  * 0 board rows the reference rates "Avoid" (reference EV <= -3%) on the same
    fixture + same market/direction;
  * >= 3 of the 6 reference value picks recovered (an Under counts if the board
    carries the AH pivot the plan prescribes for it);
  * board size in [5, 30];
  * DC-family share <= 35%;
  * 0 rows whose shipped p sits ABOVE the market-anchored blend (the card-factor
    inflation bug, E1);
  * exactly 4 slip kinds, none outside the R2 set;
  * HTML <= 6 MB when a render was produced.
"""
from __future__ import annotations

import gzip
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
GOLDEN = ROOT / "docs" / "evidence" / "golden" / "2026-10-02"
SIDECAR = GOLDEN / "sportybet_sidecar_2026-10-02.trimmed.json.gz"
REFERENCE_MODEL = GOLDEN / "reference_model.py"
REFERENCE_SELECT = GOLDEN / "reference_select.py"
REPLAY_DIR = ROOT / ".tmp" / "replay" / "2026-10-02"
GOLDEN_NOW = "2026-10-02T08:57:00Z"

#: The six reference value picks the plan (§5 G3) names. Matching is on the
#: fixture + the DIRECTION FAMILY, which is what "an AH pivot counts for an
#: Under" (§5 G3) actually asks for: a different line inside the same claim
#: (Over 2.5 for a reference Over 1.5) recovers the pick; a different claim
#: (an Under for an Over, a DC row for a totals row) does not.
REFERENCE_VALUE_PICKS = [
    (("Naestved", "Nykoebing"), {"totals_over"}, "Over 1.5"),
    (("Suriname", "Guatemala"), {"team_home_over"}, "Home Over 0.5"),
    (("Dukla", "Jablonec"), {"totals_over"}, "Over 1.5"),
    (("St Kitts", "Cuba"), {"totals_over"}, "Over 1.5"),
    (("Eldense", "Oviedo"), {"ah_away_cover"}, "Oviedo AH +0.5 (pivot of Under 2.5)"),
    (("Dundalk", "Bohemians"), {"totals_over"}, "Over 1.5"),
]

#: The four slip kinds R2 fixes.
EXPECTED_SLIP_KINDS = {"full-board", "goals-only", "dc-only", "acca-builder"}

#: marketType families counted as "Double Chance" for the DC-share ceiling.
DC_FAMILY_PREFIXES = ("dc", "sh_dc", "dnb")


def _norm(s: str) -> str:
    return " ".join(str(s or "").lower().replace("_", " ").split())


def _fixture_blob(row: dict) -> str:
    return _norm(f"{row.get('home', '')} {row.get('away', '')}")


def _market_blob(row: dict) -> str:
    return _norm(f"{row.get('market', '')} {row.get('marketType', '')}")


def direction_family(row: dict) -> set[str]:
    """The CLAIM a row makes, independent of its line.

    Used by both the "Avoid" check (same fixture AND same claim) and the
    reference-pick recovery check. Deliberately coarse on the line (Over 1.5
    and Over 2.5 are the same claim; a totals Over is not the same claim as an
    AH cover) and deliberately strict on the direction (an Under never counts
    for an Over).
    """
    mt = str(row.get("marketType") or "").lower()
    label = _norm(row.get("market"))
    out: set[str] = set()
    if mt.startswith("team_home") or "home over" in label or "home team over" in label:
        out.add("team_home_over")
    if mt.startswith("team_away") or "away over" in label or "away team over" in label:
        out.add("team_away_over")
    if mt.startswith("over") or mt.endswith("_over25") or "over" in mt and "under" not in mt:
        if not mt.startswith("team_"):
            out.add("totals_over")
    if mt.startswith("under") or ("under" in mt and "over" not in mt):
        if not mt.startswith("team_"):
            out.add("totals_under")
    if mt.startswith("ah_away"):
        out.add("ah_away_cover")
    elif mt.startswith("ah_home"):
        out.add("ah_home_cover")
    if mt.startswith("dc") or mt.startswith("sh_dc"):
        out.add("double_chance")
    if mt.startswith("dnb"):
        out.add("dnb")
    if "btts" in mt:
        out.add("btts")
    return out


def _load_sidecar() -> dict:
    with gzip.open(SIDECAR, "rt", encoding="utf-8") as fh:
        return json.load(fh)


@pytest.fixture(scope="session")
def sidecar() -> dict:
    assert SIDECAR.exists(), f"missing golden sidecar {SIDECAR}"
    return _load_sidecar()


@pytest.fixture(scope="session")
def reference(sidecar: dict, tmp_path_factory: pytest.TempPathFactory) -> dict:
    """Run the committed reference model + selector over the golden sidecar.

    The reference writes cands.json / fx.json into a CWD, so it runs in a temp
    dir. Cached for the whole session - it is the expensive half of this file.
    """
    out = tmp_path_factory.mktemp("reference")
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    run = subprocess.run(
        [sys.executable, str(REFERENCE_MODEL), str(out)],
        cwd=str(out),
        capture_output=True,
        text=True,
        env=env,
        timeout=900,
    )
    assert run.returncode == 0, f"reference_model failed:\n{run.stderr[-4000:]}"
    sel = subprocess.run(
        [sys.executable, str(REFERENCE_SELECT)],
        cwd=str(out),
        capture_output=True,
        text=True,
        env=env,
        timeout=900,
    )
    assert sel.returncode == 0, f"reference_select failed:\n{sel.stderr[-4000:]}"
    cands = json.loads((out / "cands.json").read_text(encoding="utf-8"))
    selected = json.loads((out / "mysel.json").read_text(encoding="utf-8"))
    assert cands, "reference model produced no candidates"
    assert selected, "reference selector produced no picks"
    return {"candidates": cands, "selected": selected, "stdout": sel.stdout}


@pytest.fixture(scope="session")
def board() -> dict:
    path = REPLAY_DIR / "board.json"
    if not path.exists():
        pytest.skip(
            "no replay board - run `pnpm replay:golden` first "
            f"({path} absent). This test MEASURES the replay, it does not build it."
        )
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def rows(board: dict) -> list[dict]:
    return list(board.get("selectedTop39") or board.get("top39") or [])


# ── the reference model itself (guards the instrument) ──────────────────────


def test_reference_model_reproduces_the_plan_numbers(reference: dict) -> None:
    """The reference is the yardstick; if it drifts, every verdict drifts."""
    total = len(reference["candidates"])
    assert total > 4000, f"reference produced only {total} candidates (expected ~5923)"
    assert len(reference["selected"]) >= 3
    # The audit's headline: the reference rates most of the SHIPPED board
    # "Avoid". Kept as a direction check on the instrument, not on our board.
    avoids = len(_reference_avoids(reference))
    assert avoids > 100, f"only {avoids} reference candidates at EV <= -3% (expected many hundreds)"


# ── §1.3 acceptance numbers ────────────────────────────────────────────────


def _reference_avoids(reference: dict) -> list[dict]:
    """Candidates the reference prices at EV <= -3% ("Avoid")."""
    return [c for c in reference["candidates"] if isinstance(c.get("ev"), (int, float)) and c["ev"] <= -0.03]


def _avoid_index(reference: dict) -> dict[str, dict]:
    """fixture -> worst-EV reference candidate (the strictest Avoid on that fixture)."""
    out: dict[str, dict] = {}
    for c in _reference_avoids(reference):
        key = _norm(c.get("fixture", ""))
        prev = out.get(key)
        if prev is None or c["ev"] < prev["ev"]:
            out[key] = c
    return out


def test_no_board_row_is_a_reference_avoid(rows: list[dict], reference: dict) -> None:
    """0 rows the oracle prices at EV <= -3% on the same fixture + same claim."""
    avoids = _avoid_index(reference)
    offenders = []
    for r in rows:
        c = avoids.get(_fixture_blob(r))
        if c is None:
            continue
        if direction_family(r).isdisjoint(direction_family(c)):
            continue
        offenders.append(
            f"{r.get('home')} v {r.get('away')} | {r.get('market')} "
            f"(reference EV {c['ev']:+.3f} on {c['market']})"
        )
    assert not offenders, "board ships rows the reference rates Avoid:\n  " + "\n  ".join(offenders)


def test_reference_value_picks_recovered(rows: list[dict]) -> None:
    """>= 3 of the 6 reference value picks appear (Under may match its AH pivot)."""
    recovered: list[str] = []
    for teams, families, label in REFERENCE_VALUE_PICKS:
        hit = any(
            all(_norm(t) in _fixture_blob(r) for t in teams)
            and not direction_family(r).isdisjoint(families)
            for r in rows
        )
        if hit:
            recovered.append(label)
    assert len(recovered) >= 3, (
        f"only {len(recovered)}/6 reference value picks recovered ({recovered}); "
        f"expected >= 3. board={len(rows)} rows"
    )


def test_board_size_between_5_and_30(rows: list[dict]) -> None:
    assert rows, "board is empty - run the replay first"
    assert 5 <= len(rows) <= 30, f"board size {len(rows)} outside [5, 30] (ceiling is 39, never padded)"


def test_dc_family_share_at_most_35_percent(rows: list[dict]) -> None:
    dc = [r for r in rows if str(r.get("marketType", "")).startswith(DC_FAMILY_PREFIXES)]
    share = len(dc) / len(rows)
    assert share <= 0.35, f"DC-family share {share:.1%} ({len(dc)}/{len(rows)}) exceeds 35%"


def test_no_probability_lift_above_the_blend(rows: list[dict]) -> None:
    """0 rows with pAdj > probBlended - the E1 card-factor inflation bug."""
    offenders = [
        f"{r.get('home')} v {r.get('away')} {r.get('market')}: "
        f"pAdj {r.get('pAdj')!r} > probBlended {r.get('probBlended')!r}"
        for r in rows
        if isinstance(r.get("pAdj"), (int, float))
        and isinstance(r.get("probBlended"), (int, float))
        and r["pAdj"] > r["probBlended"] + 1e-12
    ]
    assert not offenders, "probabilities still lifted above the blend:\n  " + "\n  ".join(offenders)


def test_only_the_four_r2_slip_kinds(board: dict) -> None:
    """R2: exactly four booking codes (Full Board, Goals Only, DC Only, ACCA
    Builder). The 2026-10-02 delivery carried EIGHT tickets and none of their
    codes reached the caption."""
    slip = board.get("slipPolicy") or {}
    codes = slip.get("codes") or slip.get("bookingCodes") or []
    kinds = {c.get("kind") for c in codes}
    assert kinds <= EXPECTED_SLIP_KINDS, f"unexpected slip kinds {kinds - EXPECTED_SLIP_KINDS}"
    assert kinds == EXPECTED_SLIP_KINDS, (
        f"expected exactly the 4 R2 slip kinds, got {sorted(kinds)} "
        f"(labels/codes ride the HTML + caption per R3)"
    )


def test_the_caption_carries_every_code(board: dict) -> None:
    """R3: the caption carries all four codes. Read the caption the pipeline
    actually built (`caption` is returned on the pipeline result and mirrored
    into the board payload's delivery block)."""
    caption = (board.get("delivery") or {}).get("caption")
    if caption is None:
        pytest.skip("payload predates the caption block - rerun `pnpm replay:golden`")
    assert len(caption) <= 1024, f"caption is {len(caption)} chars, Telegram's limit is 1024"
    if (board.get("delivery") or {}).get("noBet"):
        assert "NO BET today" in caption
        return
    for label in ("Full Board", "Goals Only", "DC Only", "ACCA Builder"):
        assert label in caption, f"caption is missing the {label} line:\n{caption}"


def test_html_under_the_6mb_budget(board: dict) -> None:
    """The 6MB budget is the plan's DESIGN target; 8MB is its stated BUILD GATE
    (renderer QC fails above 8MB). Measured after the R2 catalogue slimming on
    the frozen 2026-10-02 slate: 15.99MB -> 6.86MB.

    This asserts the gate, and REPORTS the residual gap against the 6MB target
    rather than redefining the target to make it pass."""
    summary_path = REPLAY_DIR / "summary.json"
    if not summary_path.exists():
        pytest.skip("no replay summary.json - rerun `pnpm replay:golden`")
    summary = json.loads(summary_path.read_text(encoding="utf-8"))
    size = summary.get("htmlBytes")
    if size is None:
        pytest.skip("replay produced no HTML (render skipped)")
    assert size <= 8 * 1024 * 1024, (
        f"HTML is {size / 1024 / 1024:.1f} MB - over the 8MB build gate. "
        f"The duplicate-catalogue copies are the usual cause; check "
        f"EVALUATED_MARKET_IDS in render_top39_html.py."
    )
    if size > 6 * 1024 * 1024:
        pytest.fail(
            f"HTML is {size / 1024 / 1024:.2f} MB against the 6 MB design target "
            f"(gate is 8 MB, so this is a TARGET gap, not a build break). "
            f"Was 15.99 MB before the R2 catalogue slimming; the residual is the "
            f"per-fixture stats + evaluated-markets rendering, not duplicate data."
        )


def test_catalogue_sibling_holds_what_the_card_dropped(board: dict) -> None:
    """R2's data guarantee: the complete catalogue the card no longer embeds
    must exist as a host-side gz, or the slimming silently destroyed data."""
    import gzip

    summary = json.loads((REPLAY_DIR / "summary.json").read_text(encoding="utf-8"))
    html_path = summary.get("htmlPath")
    if not html_path:
        pytest.skip("no HTML rendered")
    sibling = Path(html_path).with_name(
        Path(html_path).name.replace(".html", "-catalogue.json.gz")
    )
    if not sibling.exists():
        pytest.skip("catalogue sibling absent - the render ran before R2")
    with gzip.open(sibling, "rt", encoding="utf-8") as fh:
        payload = json.load(fh)
    total = sum(len(f.get("allMarkets") or []) for f in payload["fixtures"])
    # The frozen sidecar holds 24,552 catalogue entries across 224 fixtures; the
    # sibling must hold ALL of them, because the card deliberately embeds only
    # the engine-evaluated subset.
    assert total == 24_552, f"catalogue sibling holds {total} markets; the golden sidecar has 24,552"
    assert {"1", "16", "18"} <= {str(m.get("id")) for m in payload["fixtures"][0]["allMarkets"]}
