"""[Phase 8] The engine ledger's row vocabulary -> the grader's contract.

THE GAP THIS CLOSES
-------------------
`oracle_indep_run.py` writes the live ledger at `.tmp/oracle_engine/oracle_settlement.json`.
Every row it writes identifies its market the way the SCRAPER does —

    marketId  "14"   marketName "Handicap"   specifier "hcp=1:0"   selection "Home (1:0)"

while `tools/settlement/grading.py` grades a *contract* market type:

    marketType "ah_home_minus1"

Nothing in the repo translated between them, and that — not a missing schedule, not
a missing grader — is why the 185 rows sat at `result: null` forever. The
grading module is complete and correct (it grades whole/half/quarter Asian lines,
the `Over 2.25` half-win, the quarter-AH split); `settle_daily.py` is complete
and correct; and neither could ever be pointed at the engine ledger, because the
engine ledger does not speak their language. A write-back job is therefore only
half the fix: without this adapter there is nothing for it to grade.

WHY NOT REUSE `tools/oracle_engine/market_map.py`
------------------------------------------------
It is the right module for its job (a scraped OUTCOME -> contract) and it is
read-only to this phase, but it cannot express these rows:

* it maps the handicap from market id **`16`**; the ledger stamps **`14`**;
* it reads the handicap specifier with `_f()` — a plain number — while the
  ledger carries the colon form **`hcp=1:0`** (home gives one), which `_f`
  refuses;
* it has no branch for the first-half **team** totals (`69` / `70`);
* it deliberately refuses the 1X2 favourite leg
  (`match_result_is_favourite_leg:1`), because the engine will not PRICE it —
  but the ledger does contain such rows, and "we will not price it" is not a
  reason to leave a shipped row unsettled forever.

So this is a deliberately separate, ledger-shaped table. The two vocabularies
are close, and the divergence is documented here rather than papered over.

HOW A SPELLING IS ACCEPTED
--------------------------
Every market type this module emits is built as a candidate STRING and then
**parsed back with the grader's own parser**; it is accepted only if the grader
recovers the identical line. A spelling that does not round-trip is refused
with a reason, never emitted. That makes "this market type means what the
grader thinks it means" a checked property rather than a shared assumption —
which is the failure mode that produced the quarter-total bugs in
`calibrationFeed.ts` (a spelling agreed on by two modules that was wrong in
both).
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from tools.settlement import grading

#: The live ledger `oracle_indep_run.py` appends to (`.tmp/oracle_engine/`).
#: Kept here, next to the reader that knows its row shape, so a second caller
#: cannot point the write-back at `tools/settlement/data/` and quietly grade an
#: empty file.
REPO_ROOT = Path(__file__).resolve().parents[2]
ENGINE_LEDGER = REPO_ROOT / ".tmp" / "oracle_engine" / "oracle_settlement.json"

#: Where the reporting module reads ledgers from. `settlement.FILES` is the
#: authority; this is a convenience alias for callers that just want "the live
#: one". The write-back CLI defaults to it, so the alias has its intended caller.
LIVE_LEDGER = ENGINE_LEDGER


@dataclass(frozen=True)
class LedgerContract:
    """A ledger row resolved to something `grading.grade_leg` can grade.

    `reason` is the audit string for `ok=False`. It is never empty on a refusal:
    a row that could not be translated and gave no reason is indistinguishable
    from a row nobody looked at.
    """

    market_type: Optional[str]
    line: Optional[float]
    ok: bool
    reason: str = ""

    @property
    def refused(self) -> bool:
        return not self.ok


def _no(reason: str) -> LedgerContract:
    return LedgerContract(None, None, False, reason)


def _ok(market_type: str, line: Optional[float] = None, *, checked: bool = True) -> LedgerContract:
    """An accepted contract. `checked=False` is reserved for the exact-match
    families (1X2 / DC / DNB / BTTS) whose market type IS the constant, so
    there is no line to round-trip."""
    return LedgerContract(market_type, line, True, "" if checked else "exact market family")


# ── specifier parsing ──────────────────────────────────────────────────────────

def _spec(spec: Any) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in str(spec or "").split("|"):
        if "=" in part:
            k, v = part.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def _num(v: Any) -> Optional[float]:
    if isinstance(v, bool) or v is None:
        return None
    try:
        f = float(str(v).strip())
    except ValueError:
        return None
    return f if f == f and abs(f) != float("inf") else None


def _lstr(line: float) -> Optional[str]:
    """Contract line spelling: `2.5 -> '25'`, `2.0 -> '20'`, `2.25 -> '225'`.

    The engine's `x10` for whole/half lines and `x100` for quarter lines
    (`grading.parse_total_line`'s digit-count rule). Returns None for a line
    that is neither, so the caller refuses instead of inventing digits.
    """
    tenth = line * 10
    if abs(tenth - round(tenth)) < 1e-9 and 0 <= round(tenth) <= 999:
        return f"{int(round(tenth)):02d}"
    hundredth = line * 100
    if abs(hundredth - round(hundredth)) < 1e-9 and 0 < round(hundredth) <= 9999:
        return str(int(round(hundredth)))
    return None


def _total_type(
    prefix: str,
    side: str,
    line: Optional[float],
    *,
    what: str,
    team_scoped: bool = False,
) -> LedgerContract:
    """`over25` / `team_home_over05` / `fh_over05` with a ROUND-TRIP check.

    `prefix` is `""`, `"team_home_"`, `"fh_"`, `"sh_team_away_"` … ; `side` is
    `over`/`under`; `team_scoped` says the emitted type is a TEAM total, which
    the grader reads off the trailing digits rather than through
    `parse_total_line`. Either way the emitted string is fed back and rejected
    unless it recovers exactly `line` — the check must not be vacuous on the
    team-scoped branch, which is why that branch re-reads the digits itself
    rather than skipping the assertion.
    """
    if line is None:
        return _no(f"no parseable goal line for {what} - refusing to guess a line")
    if not grading.is_settleable_line(line):
        return _no(f"goal line {line} is not a whole/half/quarter line - feed bug, refusing to guess")
    digits = _lstr(line)
    if digits is None:
        return _no(f"goal line {line} has no contract spelling")
    mt = f"{prefix}{side}{digits}"

    # `fh_over15` is not itself parseable by `parse_total_line` — the grader
    # strips the `fh_`/`sh_` scope FIRST and parses the remainder. Round-trip
    # the same string the grader will actually parse, or the check rejects
    # every half-scoped total.
    probe = mt[3:] if mt.startswith(("fh_", "sh_")) else mt

    if team_scoped:
        # `unsettled_reason` strips fh_/sh_ then reads the team line off the last
        # `_` segment with the grader's own digit rule
        # (`_team_line`: keep the digits of the final segment). Mirror that rule
        # exactly — requiring the whole segment to be digits would refuse
        # `team_home_over15`, whose final segment is `over15`.
        tail = "".join(ch for ch in mt.split("_")[-1] if ch.isdigit())
        if len(tail) < 2:
            return _no(f"emitted {mt!r} does not carry a readable line")
        back = int(tail) / 10 if len(tail) <= 2 else int(tail) / 100
        if abs(back - line) > 1e-9:
            return _no(f"emitted {mt!r} reads back as {back}, not {line}")
        return _ok(mt, line)

    parsed = grading.parse_total_line(probe)
    if parsed is None:
        return _no(f"emitted {mt!r} has no parseable goal line")
    back_line, back_side = parsed
    if back_side != side or abs(back_line - line) > 1e-9:
        return _no(f"emitted {mt!r} reads back as {back_side} {back_line}, not {side} {line}")
    return _ok(mt, line)


def _ah_type(side: str, line: float) -> LedgerContract:
    """`ah_home_minus1` with a ROUND-TRIP check through `grading.parse_ah_line`.

    The digit code is taken from `grading.AH_ABS_LINE_BY_DIGITS` by VALUE, not
    spelled by hand: that table is the grader's, so a line it cannot express is
    refused here for the same reason the grader would refuse it later. (The
    `0.25 -> '025'` vs `2.25 -> '25'` asymmetry in that table is exactly why the
    spelling is looked up rather than formatted.)
    """
    tag = next((k for k, v in grading.AH_ABS_LINE_BY_DIGITS.items() if abs(v - abs(line)) < 1e-9), None)
    if tag is None:
        return _no(f"AH line {line} is not in the grader's AH_ABS_LINE_BY_DIGITS ladder")
    mt = f"ah_{side}_{'plus' if line > 0 else 'minus'}{tag}"
    parsed = grading.parse_ah_line(mt)
    if parsed is None:
        return _no(f"emitted {mt!r} has no parseable AH line")
    back_line, back_side = parsed
    if back_side != side or abs(back_line - line) > 1e-9:
        return _no(f"emitted {mt!r} reads back as {back_side} {back_line}, not {side} {line}")
    return _ok(mt, line)


#: `selection` -> contract market type, SCOPED BY MARKET FAMILY.
#:
#: Scoped, not global, and that is load-bearing rather than tidy: `Home` is a
#: 1X2 leg on marketId 1 and a DRAW-NO-BET leg on marketId 11. A single flat
#: table resolves `Home` to whichever entry sorted first and then has to
#: cross-check itself out of the other family — which is how a DNB row ends up
#: refused for looking like a 1X2 row. Within a family the selection is
#: unambiguous, so the lookup is exact and needs no cross-check at all.
_BY_FAMILY: dict[str, dict[str, str]] = {
    "1x2": {"home": "home", "1": "home", "away": "away", "2": "away",
            "draw": "draw", "x": "draw"},
    "dc": {"home or draw": "dc_1x", "1x": "dc_1x", "home/draw": "dc_1x",
           "home or away": "dc_12", "12": "dc_12", "home/away": "dc_12",
           "draw or away": "dc_x2", "x2": "dc_x2", "draw/away": "dc_x2"},
    "dnb": {"home": "dnb_home", "home or draw no bet": "dnb_home",
            "away": "dnb_away", "away or draw no bet": "dnb_away"},
    "btts": {"yes": "btts_yes", "gg": "btts_yes", "both teams to score": "btts_yes",
             "no": "btts_no", "ng": "btts_no"},
    # [2026-10-23] 2nd-half 1X2 (marketId 83). The grader already grades the
    # `sh_`-scoped stems from the SECOND-HALF score (`grading._grade`: `mt.startswith("sh_")`
    # -> `_grade_full(sh[0], sh[1], mt[3:])`), so the contract is `sh_home` / `sh_away` /
    # `sh_draw` — the same three words as the full-time 1X2, scoped to the half.
    "sh_1x2": {"home": "sh_home", "1": "sh_home", "away": "sh_away", "2": "sh_away",
               "draw": "sh_draw", "x": "sh_draw"},
}

#: marketId -> the family it may carry. A row whose marketId is absent here is
#: refused, and a row whose SELECTION resolves in a different family than its
#: marketId implies is refused too.
_MID_FAMILY: dict[str, str] = {
    "1": "1x2", "9": "dc", "10": "dc", "12": "dc", "13": "dc",
    "11": "dnb",
    "14": "ah", "16": "ah",
    "18": "total", "19": "team_total", "20": "team_total",
    "29": "btts",
    "68": "fh_total", "69": "fh_team_total", "70": "fh_team_total",
    "90": "sh_total", "91": "sh_team_total", "92": "sh_team_total",
    "83": "sh_1x2",
}

#: `hcp=H:A` — SportyBet's colon form, as the VALUE (the `hcp=` key is already
#: stripped by `_spec`): `hcp=1:0` means HOME GIVES one goal, so the line the
#: home side receives is `-1.0`; `hcp=0:1` gives the away side `+1.0`. The
#: selection's own `(1:0)` is used to CHECK that reading, never to replace it.
_HCP_RE = re.compile(r"^(-?\d+(?:\.\d+)?):(-?\d+(?:\.\d+)?)$")
#: Asian single signed line (`hcp=2.5`): the HOME handicap, the convention
#: `oracle_indep_markets.py` documents for markets 16/66/88 — `hcp=0.5`
#: has outcomes "Home (+0.5)" / "Away (-0.5)".
_SIGNED_HCP_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?$")
_SEL_AH_RE = re.compile(r"^(home|away)\s*\(([+-]?\d+(?:\.\d+)?)(?::([+-]?\d+(?:\.\d+)?))?\)")


def _sel_key(v: Any) -> str:
    return " ".join(str(v if v is not None else "").lower().split())


def _ou_side(selection: str) -> Optional[str]:
    """`over` / `under` out of a selection, or None. A selection that names a
    number (`Over 1.5`) is checked against the specifier line by the caller."""
    m = re.match(r"^(over|under)\b", selection)
    return m.group(1) if m else None


def _sel_line(selection: str) -> Optional[float]:
    """The number a selection carries (`Over 1.5` -> 1.5), else None."""
    m = re.search(r"(-?\d+(?:\.\d+)?)\s*$", selection)
    return float(m.group(1)) if m else None


def contract_for_row(row: dict) -> LedgerContract:
    """Translate ONE ledger row into a `grading.grade_leg` contract.

    A row that already carries `marketType` (everything `settle_daily.py`
    writes, and the golden rows) is passed straight through — that spelling is
    already the contract and re-deriving it would be a chance to disagree with
    the producer. Only the `marketId`-shaped rows go through the table below.

    Never raises. A refusal always carries a reason.
    """
    existing = str(row.get("marketType") or "").strip()
    if existing:
        line = _num(row.get("line"))
        return _ok(existing, line, checked=False)

    mid = str(row.get("marketId") if row.get("marketId") is not None else "").strip()
    sel_raw = row.get("selection")
    sel = _sel_key(sel_raw)
    name = _sel_key(row.get("marketName"))
    spec = _spec(row.get("specifier"))
    mid_family = _MID_FAMILY.get(mid)

    if not mid:
        return _no("row carries neither marketType nor marketId - nothing to grade")
    if mid_family is None:
        return _no(f"marketId {mid!r} is not in the ledger market table - refused, never guessed")

    # ── AH (marketId 14/16): the line lives in the specifier ─────────────
    if mid_family == "ah":
        side_m = _SEL_AH_RE.match(sel)
        if not side_m:
            return _no(f"handicap selection {sel_raw!r} is not 'Home (H:A)' / 'Away (H:A)' - refusing to guess a side")
        side = side_m.group(1)
        raw = _sel_key(spec.get("hcp"))
        m = _HCP_RE.match(raw)
        if m:
            gh, ga = float(m.group(1)), float(m.group(2))
            # Home receives -gh; away receives +ga. The selection's own bracket must
            # be the SAME PAIR, not the same number: `Home (1:0)` shows a 1 where
            # the line home receives is -1, so comparing the first number against the
            # line would refuse every handicap in the ledger. Compare pair to pair.
            line = -gh if side == "home" else ga
            sel_h, sel_a = _num(side_m.group(2)), _num(side_m.group(3) or 0)
            if sel_h is None or sel_a is None or abs(sel_h - gh) > 1e-9 or abs(sel_a - ga) > 1e-9:
                return _no(
                    f"handicap {sel_raw!r} bracket ({sel_h}:{sel_a}) disagrees with specifier "
                    f"hcp={m.group(1)}:{m.group(2)} - refusing to grade"
                )
            return _ah_type(side, line)
        # Market 16 carries a single signed number (the Asian line, HOME
        # perspective). The selection's bracket is CHECKED against it —
        # `Home (+2.5)` must be the line home receives — never used to replace
        # it. Market 14 keeps the pair form only: its numbers are goals given,
        # so reading a plain number there would flip the sign by guesswork.
        if mid != "16":
            return _no(f"handicap specifier {spec.get('hcp')!r} is not the hcp=H:A form - refusing to guess a line")
        if not _SIGNED_HCP_RE.match(raw):
            return _no(f"handicap specifier {spec.get('hcp')!r} is not a signed line - refusing to guess a line")
        home_line = float(raw)
        line = home_line if side == "home" else -home_line
        sel_h = _num(side_m.group(2))
        if sel_h is None or abs(sel_h - line) > 1e-9:
            return _no(
                f"handicap {sel_raw!r} bracket ({sel_h}) disagrees with specifier "
                f"hcp={home_line:g} read as the home line - refusing to grade"
            )
        return _ah_type(side, line)

    # ── totals: line from the specifier, side from the selection ──────────────
    if mid_family in ("total", "team_total", "fh_total", "sh_total",
                      "fh_team_total", "sh_team_total"):
        line = _num(spec.get("total"))
        side = _ou_side(sel)
        if side is None:
            return _no(f"totals selection {sel_raw!r} does not say Over or Under - refusing to guess a side")
        if line is None:
            return _no(f"totals specifier {spec.get('total')!r} is unreadable - refusing to guess a line")
        # A selection that names its own line must agree with the specifier.
        sel_line = _sel_line(sel)
        if sel_line is not None and abs(sel_line - line) > 1e-9:
            return _no(
                f"totals selection {sel_raw!r} names line {sel_line} but specifier says "
                f"total={line} - refusing to guess which is right"
            )
        if mid_family == "total":
            return _total_type("", side, line, what=f"marketId {mid}")
        if mid_family == "team_total":
            team = "home" if mid == "19" else "away"
            return _total_type(f"team_{team}_", side, line, what=f"marketId {mid}", team_scoped=True)
        if mid_family == "fh_total":
            return _total_type("fh_", side, line, what=f"marketId {mid}")
        if mid_family == "sh_total":
            return _total_type("sh_", side, line, what=f"marketId {mid}")
        # 69/70 are FIRST-half team totals, 91/92 SECOND-half — the split is by
        # the id, not by "under 70 = second half", which is what mislabels 70.
        team = "home" if mid in ("69", "91") else "away"
        half = "fh" if mid in ("69", "70") else "sh"
        return _total_type(f"{half}_team_{team}_", side, line,
                           what=f"marketId {mid}", team_scoped=True)

    # ── 2nd-half 1X2 (marketId 83): the NAME must agree it is the second half ──
    # The grader settles `sh_*` from the 2nd-half score, so a row whose own
    # marketName says something else would be graded against the wrong 45
    # minutes. The name is a cross-check here, never the source of the contract.
    if mid_family == "sh_1x2" and name and "2nd half" not in name:
        return _no(
            f"marketId {mid} carries marketName {row.get('marketName')!r}, which does not say "
            f"2nd half - refusing to grade a half-scoped 1X2 against the wrong half"
        )

    # ── the selection IS the contract: 1X2 / DC / DNB / BTTS ──────────────────
    table = _BY_FAMILY.get(mid_family)
    if table is None:
        return _no(f"market family {mid_family!r} has no selection table - refused, never guessed")
    mt = table.get(sel)
    if mt is None:
        return _no(
            f"selection {sel_raw!r} on marketId {mid} (family {mid_family!r}) has no "
            f"contract mapping - refused, never guessed"
        )
    return _ok(mt, None, checked=False)


# ── row aliasing (the shape `backtest.py` and `settlement.py` read) ───────────

def normalise_row(row: dict) -> dict:
    """One ledger row, with the field-name aliases every reader expects.

    Two ledgers, one schema family (`workflows/settlement.md`): the engine row
    says `odds_publish`, the settlement row says `odds`, and
    `backtest.py::_row_pnl` reads `odds`. Both spellings are emitted here so a
    row is readable by `backtest.py`, `settlement.py` and `reliability_curves.py`
    with no translation layer and no second row format to keep in sync.

    Mutates a COPY. The caller's dict is not touched, so a dry run really is
    read-only.
    """
    out = dict(row)
    out.setdefault("odds", out.get("odds_publish"))
    out.setdefault("odds_publish", out.get("odds"))
    out.setdefault("model_prob", out.get("p_ship"))
    out.setdefault("p_ship", out.get("model_prob"))
    out.setdefault("devig_prob", out.get("q"))
    out.setdefault("q", out.get("devig_prob"))
    out.setdefault("profit", out.get("pnl"))
    out.setdefault("pnl", out.get("profit"))
    if out.get("fixture") is None and (out.get("home") or out.get("away")):
        out["fixture"] = f"{out.get('home') or ''} v {out.get('away') or ''}".strip(" v")
    if out.get("market") is None and (out.get("selection") or out.get("marketName")):
        out["market"] = str(out.get("selection") or out.get("marketName"))
    return out


def load_ledger(path: Optional[Path] = None) -> list[dict]:
    """Read a ledger as a list of dicts. A missing file is `[]`, not an error.

    The live ledger lives in gitignored `.tmp/`, so on a fresh clone it does not
    exist; a write-back job that crashed on its first run because the ledger was
    absent would be a job that never runs.
    """
    p = Path(path) if path is not None else ENGINE_LEDGER
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if isinstance(data, dict):  # the settlement-report shape
        rows = data.get("rows")
        return rows if isinstance(rows, list) else []
    return data if isinstance(data, list) else []


# ── [W7] directive-mode (method file) row fields ──────────────────────────────

#: Fields `settle_daily.py --method` adds to a ledger row, with the value a row
#: that predates them reads as. ADDITIVE: no legacy key is renamed or removed, so
#: `normalise_row`, `settlement.py` and `reliability_curves.py` read both kinds.
METHOD_FIELDS: dict[str, Any] = {
    "method_version": None,
    "tier": None,            # "STRONG" | "SUPPORTED" (method vocabulary)
    "slips": [],             # BANKERS / GOALS / GOALRICH / ACCA39 / FULL memberships
    "green": [],
    "opposing": [],
    "applicable": [],
    "per_family": {},        # {family: {p_raw, p_debiased, vote}}
    "p": None,
    "fair": None,
    "edge": None,
    "push": None,
    "offset": None,          # per-market-type de-bias offset applied to p
    "calibration": {},       # slate-level {H, rho, S}
    "pivot": None,           # {from_type_key, step} for an Under->AH pivot
}


def method_view(row: dict) -> dict:
    """A COPY of `row` with every method field present (defaults for old rows)."""
    out = dict(row)
    for k, default in METHOD_FIELDS.items():
        if out.get(k) is None and not isinstance(default, (list, dict)):
            out.setdefault(k, default)
        elif k not in out or out[k] is None:
            out[k] = type(default)() if isinstance(default, (list, dict)) else default
    return out
