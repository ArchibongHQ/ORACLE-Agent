"""STEP 0 — the engine cross-reference. THE anti-drift mechanism.

The audit and the engine answer the same question from the same input. Until
this module existed they published into two separate documents produced by two
separate processes with NO reconciliation, which is why the audit had to GUESS
at the engine's internals ("the page's engine may include corrupt 12-41 goal
boxes") instead of citing them, and why a reader could not tell whether two
disagreeing numbers were a bug or a genuine finding.

This module makes the comparison machine-checkable. For every audit candidate it
returns one of three verdicts and, when they diverge, a NAMED reason code:

    agree     the engine seated the same fixture on the equivalent market
    disagree  the engine seated the same fixture on a DIFFERENT market
              (reason: engine-seated-different-market, with both quoted)
    silent    the engine boarded nothing for this fixture
              (reason: engine-no-seat)

The engine's own `tallyScore`, `tallyIndicators`, grade and stake are quoted
verbatim and rendered beside the audit's count. Agreement is confirmation;
disagreement is the day's finding. Neither is an embarrassment — an unreported
divergence is.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

# ---------------------------------------------------------------------------
# fixture identity
# ---------------------------------------------------------------------------
_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def norm_team(name: str) -> str:
    """Case/punctuation-insensitive team key. The audit and the engine read the
    same sidecar, so names should already match — this only absorbs formatting
    differences (trailing dots, double spaces, case) so a cosmetic mismatch
    cannot masquerade as a modelling disagreement."""
    return _NON_ALNUM.sub("", (name or "").lower())


def fixture_key(home: str, away: str) -> str:
    return f"{norm_team(home)}|{norm_team(away)}"


# ---------------------------------------------------------------------------
# market identity — ONE canonical token space for both sides
# ---------------------------------------------------------------------------
_HALF_PREFIXES = (
    # The engine writes "FH"/"SH" and its marketType writes "fh_over05"; the
    # audit's runner writes "1H"/"2H". Both vocabularies must land on the same
    # tag or every first-half pick on the board reports a spurious disagreement
    # with the engine row it actually shares (5 of 28 rows on 2026-09-27).
    ("2nd half", "sh"),
    ("second half", "sh"),
    ("1st half", "fh"),
    ("first half", "fh"),
    ("2h", "sh"),
    ("h2", "sh"),
    ("1h", "fh"),
    ("h1", "fh"),
    ("ht", "fh"),
    ("fh", "fh"),
    ("sh", "sh"),
)

_NUM = re.compile(r"(\d+(?:\.\d+)?)")

# Two-result phrases, in BOTH vocabularies, that name a double chance. The
# engine says "Double Chance 12" / "dc_12"; the audit's runner says
# "RESULT HOME/AWAY". Without this table every DC overlap tokenised one side as
# `dc` and the other as nothing at all, so the cross-reference reported a
# DISAGREEMENT on markets the two sides actually shared (7 of 28 board rows on
# 2026-09-27 were DC).
_DC_PHRASES: tuple[tuple[str, str], ...] = (
    ("home away", "12"), ("away home", "12"), ("home or away", "12"), ("away or home", "12"),
    ("home draw", "1x"), ("draw home", "1x"), ("home or draw", "1x"), ("draw or home", "1x"),
    ("draw away", "x2"), ("away draw", "x2"), ("draw or away", "x2"), ("away or draw", "x2"),
)

# Union ("X or Y" across two DIFFERENT market dimensions) markers. A combo is a
# strictly harder bet than either leg, so it must never tokenise as its goals
# leg — "COMBO HOME OR OVER" collapsing to "over" would let it agree with a
# plain Over 2.5.
_UNION_MARKERS: tuple[str, ...] = ("or over", "or under", "or gg", "or ng", "or btts")


def market_token(*parts: str | None) -> str:
    """Canonical market token from any mixture of engine and audit descriptors.

    Both sides feed this: the engine's human `market` label and `marketType`
    ("Over 2.5 Goals"/"over25", "Double Chance 12"/"dc_12", "FH Over 0.5"/
    "fh_over05") and the audit's runner family label ("TOTAL GOALS OVER 2.5",
    "RESULT HOME/AWAY", "TEAM HOME FT OVER 0.5"). Producing one token space from
    two vocabularies is the entire mechanism that lets equivalence be asserted
    rather than eyeballed.

    THREE things are part of a token, because dropping any of them produced
    agreement between bets that merely look alike:
      · HALF scope — "fh_over:0.5" is never "over:0.5".
      · TEAM scope — the engine ships "Home Over 0.5" (`team_home_over05`) beside
        "Over 2.5 Goals"; both are totals, but they are different bets, so a
        plain match total must not match a team total.
      · the LINE, where the market carries one.

    An unrecognised selection does NOT become a shared bucket like "other": it
    becomes an OPAQUE token built from its own label, so two different
    composites can never compare equal (a bare "other" made "HOME WIN BOTH
    HALVES" agree with "HOME WIN TO NIL") while two identically labelled
    selections still do. Engine/audit vocabulary mismatches therefore surface as
    REPORTED disagreements, never as silent agreement — the failure mode is a
    finding, not a lie.
    """
    text = " ".join(str(p) for p in parts if p)
    low = text.lower().replace("_", " ").replace("-", " ").replace("=", " ")
    # [2026-09-27] Engine `marketType` tokens carry the line WITHOUT a decimal
    # point — "over25" = Over 2.5, "team home over05" = 0.5, "corners over95" =
    # 9.5. Read as-is the digits parse as a WHOLE number, so `market_token
    # ("over25")` produced "over:25" and never equalled the label's "over:2.5":
    # any engine row carrying its marketType without its `market` label would
    # have published a FALSE disagreement with the engine — the one failure mode
    # this module exists to make impossible. A glued word ("over25") is
    # therefore read as tenths, exactly as the engine's own vocabulary defines
    # it; a spaced label ("Over 2.5", "Over 12 Corners") is left untouched.
    low = re.sub(r"\b(over|under)(\d)(\d+)\b", r"\1 \2.\3", low)
    flat = low.replace("/", " ")          # "home/away" -> "home away"
    words = flat.split()

    half = ""
    for needle, tag in _HALF_PREFIXES:
        if needle in words or flat.startswith(needle + " "):
            half = tag
            break
    prefix = f"{half}_" if half else ""

    # --- team scope -------------------------------------------------------
    scope = ""
    if "team home" in flat or flat.startswith("home over") or flat.startswith("home under"):
        scope = "h"
    elif "team away" in flat or flat.startswith("away over") or flat.startswith("away under"):
        scope = "a"

    # --- double chance (both vocabularies) --------------------------------
    dc = ""
    for phrase, code in _DC_PHRASES:
        if phrase in flat:
            dc = code
            break
    # Bare codes ("dc_12", "12") are consulted ONLY when no over/under word is
    # present: "Over 12 Corners" contains the word "12" and is emphatically not
    # Double Chance 1-2.
    has_line_word = ("over" in words or "under" in words
                     or any(w[:4] == "over" and w[4:5].isdigit() for w in words)
                     or any(w[:5] == "under" and w[5:6].isdigit() for w in words))
    if not dc and not has_line_word:
        for word, code in (("1x", "1x"), ("x2", "x2"), ("12", "12")):
            if word in words or f"dc {word}" in flat:
                dc = code
                break
    if dc:
        return f"{prefix}{scope + '_' if scope else ''}dc_{dc}"

    # --- union / combo: never its legs ------------------------------------
    if flat.startswith("combo") or any(marker in flat for marker in _UNION_MARKERS):
        return f"{prefix}?{re.sub(r'[^a-z0-9]+', '', flat)}"

    # --- selection --------------------------------------------------------
    side = ""
    if "dnb" in words or "draw no bet" in flat:
        side = "dnb"
    elif "btts" in words or "both teams" in flat or "gg" in words or "ng" in words:
        side = "btts_no" if ("no" in words or "ng" in words) else "btts_yes"
    elif "over" in words or any(w[:4] == "over" and w[4:5].isdigit() for w in words):
        side = "over"
    elif "under" in words or any(w[:5] == "under" and w[5:6].isdigit() for w in words):
        side = "under"

    if not side:
        # Unrecognised vocabulary (handicaps, clean sheets, HT/FT, correct
        # score, 1X2 in a wording this table has never seen): opaque, and
        # reported as a disagreement rather than guessed into agreement.
        return f"{prefix}?{re.sub(r'[^a-z0-9]+', '', flat)}"

    m = _NUM.search(flat)
    line = m.group(1) if m else ""
    if side in ("dnb",) or side.startswith("btts"):
        line = ""  # these carry no goal line
    return f"{prefix}{scope + '_' if scope else ''}{side}{':' + line if line else ''}"


def tokens_equivalent(a: str, b: str) -> bool:
    """True when two canonical tokens name the same selection.

    Half-scoped markets are only equivalent to half-scoped ones: "fh_over:0.5"
    is never the same bet as "over:0.5", and treating them as equal would
    fabricate agreement on the first-half boundary — exactly the micro-market
    the audit spends its effort on.
    """
    if not a or not b:
        return False
    if a == b:
        return True
    sa, _, la = a.partition(":")
    sb, _, lb = b.partition(":")
    return sa == sb and (not la or not lb)


# ---------------------------------------------------------------------------
# the engine artifact
# ---------------------------------------------------------------------------
class EngineRef:
    """Read-only view of the engine's shipped board.

    Never consulted for a model probability, an odds or a threshold — only for
    the engine's OWN published verdicts, so the audit can state agreement or
    disagreement. Using it as an INPUT would make the audit a copy of the engine
    and destroy the independence that justifies its existence.
    """

    def __init__(self, artifact: dict | None, path: Path | None = None,
                 load_error: str | None = None):
        self.artifact = artifact or {}
        self.path = path
        self.load_error = load_error
        self.available = bool(artifact)
        self._by_fixture: dict[str, list[dict]] = {}
        self._grade: dict[tuple[str, str], dict] = {}
        if not self.available:
            # Never fabricate an engine verdict. If the artifact is missing the
            # audit still runs and says so, loudly, in the governance panel.
            return
        rows = list(self.artifact.get("selectedTop39") or [])
        for r in rows:
            self._by_fixture.setdefault(fixture_key(r.get("home"), r.get("away")), []).append(r)
        for s in self.artifact.get("strengthIndex") or []:
            key = (fixture_key(s.get("home"), s.get("away")), market_token(s.get("market")))
            self._grade[key] = s

    @classmethod
    def load(cls, path: Path) -> "EngineRef":
        try:
            return cls(json.loads(Path(path).read_text(encoding="utf-8")), Path(path))
        except FileNotFoundError:
            return cls(None, Path(path), "artifact-missing")
        except (json.JSONDecodeError, OSError) as exc:  # pragma: no cover - defensive
            return cls(None, Path(path), f"artifact-unreadable:{type(exc).__name__}")

    # -- queries -----------------------------------------------------------
    @property
    def row_count(self) -> int:
        return sum(len(v) for v in self._by_fixture.values())

    def rows_for(self, home: str, away: str) -> list[dict]:
        return list(self._by_fixture.get(fixture_key(home, away), []))

    def grade_for(self, home: str, away: str, market: str) -> dict | None:
        return self._grade.get((fixture_key(home, away), market_token(market)))

    def census(self) -> dict:
        vc = (self.artifact.get("vetoCensus") or {}) if self.available else {}
        harness = self.artifact.get("validationHarness")
        return {
            "available": self.available,
            "reason": self.load_error,
            "analysisVersion": self.artifact.get("analysisVersion"),
            "boardRows": self.row_count,
            "vetoCensusTotal": vc.get("total"),
            "vetoCensusCategories": len(vc.get("byCategory") or {}),
            "validationHarness": harness.get("mode") if isinstance(harness, dict) else harness,
            "mdScreenCensus": self.artifact.get("mdScreenCensus"),
            "webGate": self.artifact.get("webGate"),
        }

    def cross_reference(self, home: str, away: str, market: str) -> dict:
        """The verdict for one audit candidate."""
        if not self.available:
            return {"verdict": "unknown", "reason": self.load_error or "artifact-missing",
                    "engine": None}
        rows = self.rows_for(home, away)
        if not rows:
            return {"verdict": "silent", "reason": "engine-no-seat", "engine": None}
        want = market_token(market)
        for r in rows:
            if tokens_equivalent(want, market_token(r.get("market"), r.get("marketType"))):
                return {"verdict": "agree", "reason": None,
                        "engine": _quote(r, self.grade_for(home, away, r.get("market")) or {})}
        # The engine seated this fixture on something else — quote BOTH, and name
        # the market it preferred, so the divergence is a finding with a name
        # rather than a mystery.
        r = rows[0]
        return {
            "verdict": "disagree",
            "reason": "engine-seated-different-market",
            "engine": _quote(r, self.grade_for(home, away, r.get("market")) or {}),
            "engineTokens": [market_token(x.get("market"), x.get("marketType")) for x in rows],
            "auditToken": want,
        }


def _quote(row: dict, grade: dict) -> dict:
    """The engine's own published numbers, quoted verbatim — never recomputed."""
    return {
        "market": row.get("market"),
        "marketType": row.get("marketType"),
        "odds": row.get("bookOdds"),
        "modelProb": row.get("modelProb"),
        "bookProb": row.get("bookProb"),
        "ev": row.get("ev"),
        "edge": row.get("edge"),
        "tier": row.get("tier"),
        "grade": grade.get("grade"),
        "indicatorCount": grade.get("indicatorCount"),
        "stakePct": grade.get("stakePct") if grade else row.get("stakePct"),
        "tallyScore": row.get("tallyScore"),
        "tallyIndicators": [
            {"id": i.get("id"), "value": i.get("value"), "weight": i.get("weight")}
            for i in (row.get("tallyIndicators") or [])
        ],
        "goalConfluence": (row.get("goalConfluence") or {}).get("count"),
        "lambdaBasis": row.get("lambdaBasis"),
        "lambda": row.get("lambda"),
        "kickoffUtc": row.get("kickoffUtc"),
    }
