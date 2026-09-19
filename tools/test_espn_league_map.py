#!/usr/bin/env python3
"""Tests for ESPN_LEAGUE_MAP (scrape_fixtures.py) — offline, no network.

Run: python tools/test_espn_league_map.py

[2026-09-19] Seven slugs in this map pointed at competitions ESPN does not
serve (`isl.1`, `che.1`, `far.cup`, `ltu.cup`, `est.cup`, `qat.1`, `usa.3`).
They could never return a fixture, but each emitted a permanent
`HTTP Error 400: Bad Request` WARN on every run. Because the tier was ALSO
403-ing all 36 leagues (a custom User-Agent is rejected — see
ESPN_SEND_NO_USER_AGENT), the dead slugs were indistinguishable from the auth
failure: two different bugs wearing the same WARN. These tests pin the
invariants that keep that from coming back:

  * no slug from the known-dead list is re-added (re-adding one requires
    re-verifying against the catalog — the URL is in the map's comment);
  * every display name is a real, non-empty label;
  * every ESPN display name still appears in the TS priority set, which is the
    documented sync contract at packages/runtime/src/selectFixtures.ts:23.
    That set is a deliberate SUPERSET — it also lists leagues supplied by
    SportyBet/LiveScore/browser tiers — so this asserts containment, not
    equality.
"""
import re
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import scrape_fixtures as sf

REPO_ROOT = Path(__file__).resolve().parent.parent
SELECT_FIXTURES_TS = REPO_ROOT / "packages" / "runtime" / "src" / "selectFixtures.ts"

# Verified absent from ESPN's soccer catalog on 2026-09-19 (219 leagues,
# https://sports.core.api.espn.com/v2/sports/soccer/leagues?limit=500) and
# confirmed 400 Bad Request when requested directly. See the map's comment.
DEAD_SLUGS = {
    "isl.1": "Iceland — ESPN serves no Icelandic league under any spelling",
    "che.1": "Switzerland — no Swiss league in ESPN's catalog",
    "far.cup": "Faroe Islands Cup — not in the catalog",
    "ltu.cup": "Lithuanian Cup — not in the catalog",
    "est.cup": "Estonian Cup — not in the catalog",
    "qat.1": "Qatar — no Qatari league in ESPN's catalog",
    "usa.3": "USL League Two does not exist in ESPN (only usa.usl.1 / usa.usl.l1)",
}

# Leagues ESPN DOES serve and that return events, deliberately NOT added by the
# bug fix (a coverage decision for the owner, not a completeness repair).
KNOWN_AVAILABLE_NOT_MAPPED = ("swe.1", "aut.1", "usa.usl.1", "usa.usl.l1")


class TestNoDeadSlugs(unittest.TestCase):
    def test_dead_slugs_are_absent(self):
        for slug, why in DEAD_SLUGS.items():
            self.assertNotIn(
                slug, sf.ESPN_LEAGUE_MAP,
                f"{slug} is back in ESPN_LEAGUE_MAP — re-verify it against the "
                f"catalog first ({why}). A dead slug costs a 400 WARN every run.")

    def test_map_still_covers_the_main_leagues(self):
        # Removing dead entries must not have removed live ones.
        for slug in ("eng.1", "esp.1", "ger.1", "ita.1", "fra.1", "ned.1",
                     "por.1", "bel.1", "sco.1", "nor.1", "den.1", "usa.1",
                     "mex.1", "bra.1", "arg.1", "jpn.1", "uefa.champions"):
            self.assertIn(slug, sf.ESPN_LEAGUE_MAP, f"{slug} went missing")


class TestDisplayNames(unittest.TestCase):
    def test_every_value_is_a_non_empty_label(self):
        for slug, name in sf.ESPN_LEAGUE_MAP.items():
            self.assertTrue(name.strip(), f"{slug} has a blank display name")
            self.assertEqual(name, name.strip(), f"{slug} name has stray spaces")

    def test_values_are_unique(self):
        # A duplicated display name would make two competitions indistinguishable
        # in today.txt (the label is the only league signal that survives).
        names = list(sf.ESPN_LEAGUE_MAP.values())
        self.assertEqual(len(names), len(set(names)),
                         f"duplicate display names: "
                         f"{[n for n in names if names.count(n) > 1]}")

    def test_slugs_look_like_espn_slugs(self):
        for slug in sf.ESPN_LEAGUE_MAP:
            self.assertRegex(slug, r"^[a-z0-9.]+$", f"malformed slug {slug!r}")


class TestPrioritySetSync(unittest.TestCase):
    """packages/runtime/src/selectFixtures.ts:23 — 'Keep in sync with
    ESPN_LEAGUE_MAP values'. Containment is the real invariant."""

    def _priority_leagues(self) -> set[str]:
        src = SELECT_FIXTURES_TS.read_text(encoding="utf-8")
        block = src.split("ORACLE_PRIORITY_LEAGUES", 1)[1].split("]);", 1)[0]
        return set(re.findall(r'^\s*"([^"]+)",', block, re.M))

    def test_ts_file_is_readable(self):
        self.assertTrue(SELECT_FIXTURES_TS.exists(), str(SELECT_FIXTURES_TS))
        self.assertGreater(len(self._priority_leagues()), 20)

    def test_all_espn_names_are_priority_ranked(self):
        ts = self._priority_leagues()
        self.assertEqual(
            sorted(set(sf.ESPN_LEAGUE_MAP.values()) - ts), [],
            "an ESPN display name lost its Tier-0 priority ranking — either "
            "the spelling drifted or the TS set was trimmed wrongly")


if __name__ == "__main__":
    unittest.main(verbosity=2)
