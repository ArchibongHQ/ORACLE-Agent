"""[2026-09-05 Phase 8] Python-side behavior tests for the SRL/virtual +
youth/reserve/women exclusion at SCRAPE time (_sportybet_event_to_record).

Run: python tools/test_srl_exclusion.py
No network.
"""
import unittest

import scrape_fixtures as sf


def _ev(home, away, league):
    return {"eventId": f"{home}|{away}", "homeTeamName": home,
            "awayTeamName": away, "estimateStartTime": 1785912000000,
            "totalMarketSize": 10, "league": league}


class TestScrapePh8Exclusion(unittest.TestCase):
    def test_esport_token_keeps_real_clubs(self):
        # Desportivo / Esporte are genuine football clubs — the OLD "esports?"
        # substring discarded them; the token-anchored pattern must keep them.
        for home, away, league in (
            ("Desportivo Aves", "Tondela", "Liga Portugal 2"),
            ("Esporte Clube Bahia", "Vitoria", "Brazil Serie A"),
            ("Desportivo Brasil", "Ferroviaria", "Brazil Serie D"),
        ):
            rec = sf._sportybet_event_to_record(_ev(home, away, league), league)
            self.assertIsNotNone(rec, f"{home} v {away} should NOT be dropped")

    def test_srl_virtual_still_dropped(self):
        for league in ("Virtual Bundesliga", "Esoccer Battle", "Simulated Reality",
                       "Premier League SRL"):
            rec = sf._sportybet_event_to_record(
                _ev("A", "B", league), league)
            self.assertIsNone(rec, f"{league} should drop")

    def test_youth_reserve_women_KEPT_owner_step4(self):
        # [2026-09-07 owner — Step 4, commit c0cbc86] U21/U23/youth/reserve/women
        # leagues are REAL fixtures with REAL scraped data (900+ markets) — they
        # must NOT be dropped at scrape time. The engine pivots their candidate
        # pool to goals-markets only (shouldPivotGoalsOnly) downstream. The old
        # Phase-8 `return None` here silently removed Damac U21 v AL Riyadh U21,
        # AL Wahda v AL Dhafra U23, Molde FK 2 v Aalesund 2 — all of which appear
        # on the owner's delivered cards. The TS runtime gate (selectFixtures.ts)
        # was simultaneously retired for this class.
        for league in ("U19 Bundesliga", "Women's Super League",
                       "Reserve League", "Liga Reservisten",
                       "Primera Division Femenino", "B Team League"):
            rec = sf._sportybet_event_to_record(_ev("A", "B", league), league)
            self.assertIsNotNone(rec, f"{league} should be KEPT (owner Step 4)")

    def test_senior_leagues_keep(self):
        # "Premier League 2" is NOT covered (standalone number, no age-group);
        # same as the TS behavior — it is honest to keep rather than guess.
        for league in ("Premier League", "La Liga", "Serie A", "Liga Portugal",
                       "Campeonato Paulista A2", "Premier League 2",
                       "2. Bundesliga"):
            rec = sf._sportybet_event_to_record(_ev("A", "B", league), league)
            # Only truly youth/reserve/women drop; senior stays
            self.assertIsNotNone(rec, f"{league} should be kept")

    def test_malformed_drops(self):
        self.assertIsNone(sf._sportybet_event_to_record(
            {"homeTeamName": "A", "awayTeamName": ""}, "L"))


if __name__ == "__main__":
    unittest.main(verbosity=2)