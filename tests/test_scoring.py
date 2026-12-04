from __future__ import annotations

import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from scripts.cache import maybe_compact
from scripts.espn import fetch_injury_details
from scripts.names import normalize_name
from scripts.scoring import compute_fp, hit_rate, weekly_probability
from scripts.transform import (
    build_daily_watch, build_game_logs, compute_metrics, eligible_tabs,
    injury_detail_for_player, player_positions, small_sample_threshold,
)


class ScoringTests(unittest.TestCase):
    def test_missing_stats_are_zero(self):
        fp, bonus = compute_fp({})
        self.assertEqual(fp, 0.0)
        self.assertTrue(all(value == 0.0 for value in bonus.values()))

    def test_base_double_double(self):
        fp, bonus = compute_fp({
            "pts": 30, "tpm": 5, "reb": 10, "ast": 10,
            "stl": 1, "blk": 1, "to": 3, "tf": 0, "ff": 0,
        })
        # 15 + 2.5 + 10 + 10 + 2 + 2 - 3 + DD 1 + TD 2 = 41.5
        self.assertEqual(fp, 41.5)
        self.assertEqual(bonus["dd"], 1.0)
        self.assertEqual(bonus["td"], 2.0)

    def test_triple_double_and_50_point_stack(self):
        fp, bonus = compute_fp({
            "pts": 50, "tpm": 10, "reb": 10, "ast": 10,
            "stl": 0, "blk": 0, "to": 0, "tf": 0, "ff": 0,
        })
        # 25 + 5 + 10 + 10 = 50; DD 1 + TD 2 + 40+ 2 + 50+ 2 = 57
        self.assertEqual(fp, 57.0)
        self.assertEqual(bonus["dd"], 1.0)
        self.assertEqual(bonus["td"], 2.0)
        self.assertEqual(bonus["b40"], 2.0)
        self.assertEqual(bonus["b50"], 2.0)

    def test_assist_and_rebound_bonuses(self):
        fp, bonus = compute_fp({
            "pts": 10, "tpm": 0, "reb": 20, "ast": 15,
            "stl": 0, "blk": 0, "to": 0, "tf": 0, "ff": 0,
        })
        # 5 + 20 + 15 + DD 1 + TD 2 + 15AST 2 + 20REB 2 = 47
        self.assertEqual(fp, 47.0)
        self.assertEqual(bonus["b15ast"], 2.0)
        self.assertEqual(bonus["b20reb"], 2.0)

    def test_negative_fouls(self):
        fp, _ = compute_fp({
            "pts": 20, "tpm": 0, "reb": 0, "ast": 0,
            "stl": 0, "blk": 0, "to": 0, "tf": 2, "ff": 1,
        })
        # 10 - 4 - 2 = 4
        self.assertEqual(fp, 4.0)

    def test_steal_block_double_double(self):
        fp, bonus = compute_fp({
            "pts": 8, "tpm": 0, "reb": 4, "ast": 3,
            "stl": 10, "blk": 10, "to": 0, "tf": 0, "ff": 0,
        })
        # 4 + 4 + 3 + 20 + 20 + DD 1 = 52 (only two categories)
        self.assertEqual(fp, 52.0)
        self.assertEqual(bonus["td"], 0.0)

    def test_hit_rate_and_weekly_probability(self):
        games = [{"fp": 30}, {"fp": 29}, {"fp": 40}, {"fp": 10}]
        self.assertEqual(hit_rate(games, 30), 0.5)
        self.assertEqual(hit_rate([], 30), None)
        self.assertAlmostEqual(weekly_probability(0.5), 1 - 0.5 ** 3.5, places=6)
        self.assertEqual(weekly_probability(None), None)
        self.assertEqual(weekly_probability(1), 1.0)
        self.assertEqual(weekly_probability(0), 0.0)


class NameAndPositionTests(unittest.TestCase):
    def test_normalize_name(self):
        self.assertEqual(normalize_name("Luka Dončić"), "luka doncic")
        self.assertEqual(normalize_name("P.J. Washington"), "pj washington")
        self.assertEqual(normalize_name("Robert Williams III"), "robert williams")
        self.assertEqual(normalize_name("De'Andre Hunter"), "deandre hunter")
        self.assertEqual(normalize_name("Nickeil Alexander-Walker"), "nickeil alexander walker")

    def test_positions_and_tabs(self):
        self.assertEqual(player_positions({"fantasy_positions": ["PG", "SG"]}), ["PG", "SG"])
        self.assertEqual(eligible_tabs(["PG", "SG"]), ["PG", "SG", "G", "U"])
        self.assertEqual(eligible_tabs(["SF", "PF"]), ["SF", "PF", "F", "U"])
        self.assertEqual(eligible_tabs(["C"]), ["C", "U"])
        self.assertEqual(player_positions({"position": "G", "fantasy_positions": []}), ["PG", "SG"])


class NewMetricAndInjuryTests(unittest.TestCase):
    def test_fp_per_min_l10_uses_average_fp_over_average_minutes(self):
        games = [
            {"fp": 12.345, "min": 30},
            {"fp": 18.0, "min": 30},
        ]
        metrics = compute_metrics(games, date(2026, 12, 4))
        self.assertEqual(metrics["fp_per_min_l10"], 0.506)

    def test_fp_per_min_is_null_for_missing_or_zero_minutes(self):
        self.assertIsNone(compute_metrics([], date(2026, 12, 4))["fp_per_min_l10"])
        self.assertIsNone(compute_metrics([{"fp": 15, "min": 0}], date(2026, 12, 4))["fp_per_min_l10"])

    def test_injury_comments_and_espn_id_link_are_parsed(self):
        payload = {"injuries": [{"injuries": [{
            "status": "Out",
            "shortComment": "Will miss two games.",
            "athlete": {"displayName": "Test Player", "links": [
                {"href": "https://www.espn.com/nba/player/_/id/1234567/test-player"}
            ]},
        }, {
            "status": "Day-To-Day",
            "longComment": "An ankle sprain was noted.",
            "returnDate": "2026-12-08",
            "athlete": {"uid": "s:40~l:46~a:7654321"},
        }]}]}
        with patch("scripts.espn.get_json", return_value=payload):
            details = fetch_injury_details()
        self.assertEqual(details["1234567"], "Out — Will miss two games.")
        self.assertEqual(details["7654321"], "Day-To-Day — An ankle sprain was noted. (預計回歸 2026-12-08)")

    def test_injury_fetch_failure_returns_none(self):
        with patch("scripts.espn.get_json", return_value=None):
            self.assertIsNone(fetch_injury_details())

    def test_injury_detail_is_mapped_through_espn_id(self):
        details = {"1234567": "Out — test note"}
        self.assertEqual(injury_detail_for_player("sleeper-1", {"sleeper-1": "1234567"}, details), "Out — test note")
        self.assertEqual(injury_detail_for_player("sleeper-2", {"sleeper-2": "7654321"}, details), "")

    def test_zero_minute_dnp_is_not_a_game_log(self):
        game = {
            "id": "test-game",
            "date": "2026-11-01",
            "players": [
                {"espn_id": "dnp", "min": 0, "pts": 0},
                {"espn_id": "played", "min": 30, "pts": 12},
            ],
        }
        logs = build_game_logs([game], {"dnp": "s-dnp", "played": "s-played"})
        self.assertNotIn("s-dnp", logs)
        self.assertEqual(logs["s-played"][0]["min"], 30)
        self.assertEqual(logs["s-played"][0]["pts"], 12)


class DynamicSampleAndWatchTests(unittest.TestCase):
    def test_dynamic_small_sample_threshold_floor_ratio_and_cap(self):
        self.assertEqual(small_sample_threshold(0), 8)
        self.assertEqual(small_sample_threshold(20), 8)
        self.assertEqual(small_sample_threshold(30), 12)
        self.assertEqual(small_sample_threshold(37), 14.8)
        self.assertEqual(small_sample_threshold(40), 15)
        self.assertEqual(small_sample_threshold(80), 15)

    def test_watch_includes_30_plus_and_free_agent_24_plus_only_on_latest_date(self):
        date_latest = "2026-12-04"
        players = [
            {"id": "rostered", "name": "Rostered 30", "team": "LAL", "avg_min": 30,
             "roster": {"is_free_agent": False}, "last10": [{"date": date_latest, "fp": 30, "min": 36}]},
            {"id": "fa24", "name": "Free Agent 24", "team": "BOS", "avg_min": 20,
             "roster": {"is_free_agent": True}, "last10": [{"date": date_latest, "fp": 24, "min": 25}]},
            {"id": "rostered24", "name": "Rostered 24", "team": "NYK", "avg_min": 28,
             "roster": {"is_free_agent": False}, "last10": [{"date": date_latest, "fp": 29.9, "min": 30}]},
            {"id": "fa23", "name": "Free Agent 23", "team": "MIA", "avg_min": 10,
             "roster": {"is_free_agent": True}, "last10": [{"date": date_latest, "fp": 23.9, "min": 12}]},
            {"id": "old30", "name": "Old Game 30", "team": "CHI", "avg_min": 30,
             "roster": {"is_free_agent": False}, "last10": [{"date": "2026-12-03", "fp": 35, "min": 40}]},
        ]
        watch = build_daily_watch(players, date_latest)
        self.assertEqual({p["id"] for p in watch["players"]}, {"rostered", "fa24"})
        rostered = next(p for p in watch["players"] if p["id"] == "rostered")
        free_agent = next(p for p in watch["players"] if p["id"] == "fa24")
        self.assertEqual(rostered["min_delta"], 6)
        self.assertEqual(free_agent["min_delta"], 5)
        self.assertEqual(watch["latest_game_date"], date_latest)


class CacheGuardTests(unittest.TestCase):
    def test_empty_games_never_truncates_existing_cache(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "games_2026.jsonl"
            original = '{"id": "1", "date": "2026-11-01"}\n'
            path.write_text(original, encoding="utf-8")
            with patch("scripts.cache.games_path", return_value=path):
                self.assertFalse(maybe_compact("2026", {}))
            self.assertEqual(path.read_text(encoding="utf-8"), original)


if __name__ == "__main__":
    unittest.main()
