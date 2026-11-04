"""Kaggle / Understat club tables describe senior men's first teams: youth, reserve and women's fixtures must
not receive them, accented names must fold before lookup, and stale availability rows must not be 'current'."""
from datetime import datetime, timedelta, timezone

import pytest

from tools import scrape_fixtures as S


@pytest.mark.parametrize("ev,senior", [
    ({"league": "Premier League", "home": "Leeds United", "away": "Arsenal"}, True),
    ({"league": "U19 DFB Nachwuchsliga", "home": "Eintracht Frankfurt", "away": "Mainz"}, False),
    ({"league": "Juvenil", "home": "Athletic Bilbao", "away": "Elche CF U19"}, False),
    ({"league": "Eredivisie Women", "home": "Ajax Amsterdam", "away": "PSV"}, False),
    ({"league": "A-League Women", "home": "Perth Glory FC", "away": "Sydney FC"}, False),
    ({"league": "Diski Challenge Reserves", "home": "AmaZulu", "away": "Chiefs"}, False),
    ({"league": "Segunda", "home": "Espanyol Barcelona B", "away": "Getafe"}, False),
    ({"league": "Russia Cup", "home": "Orenburg-2", "away": "Samara"}, False),
    ({"league": "Bundesliga", "home": "Bayern Munich II", "away": "Dortmund"}, False),
    ({"league": "Serie A", "home": "Como 1907", "away": "Venezia FC"}, True),
    ({"league": "Serie B", "home": "Benevento Calcio", "away": "Brescia"}, True),
])
def test_senior_men_gate(ev, senior):
    assert S.is_senior_men_fixture(ev) is senior


def test_accents_fold_before_normalise_deletes_them():
    assert S.normalise("Sporting Gijón") == "sporting gijn"                          # the old, unmatched key
    assert S.normalise(S._fold_accents("Sporting Gijón")) == "sporting gijon"        # what the lookup now uses
    assert S._fold_accents("Borussia Mönchengladbach") == "Borussia Monchengladbach"


def test_availability_rows_older_than_the_cap_are_dropped(tmp_path, monkeypatch):
    fresh = (datetime.now(timezone.utc) - timedelta(days=40)).date().isoformat()
    old = (datetime.now(timezone.utc) - timedelta(days=900)).date().isoformat()
    p = tmp_path / "availability_features.csv"
    p.write_text(
        "club,date,availability_idx,key_player_present\n"
        f"Venezia FC,{fresh},0.8,1\nQueens Park Rangers,{old},0.5,0\nAtlético Madrid,{fresh},0.9,1\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(S, "_AVAILABILITY_TABLE_PATH", p)
    t = S._load_availability_table()
    assert S._availability_for(t, "Venezia FC")["idx"] == 0.8
    assert S._availability_for(t, "Queens Park Rangers") is None                     # 2.5-year-old row is not current
    assert S._availability_for(t, "Atletico Madrid")["idx"] == 0.9                   # accented table name, plain lookup
