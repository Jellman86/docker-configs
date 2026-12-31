from __future__ import annotations

import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "app"))
import server  # noqa: E402

KEY = "made-up-key-for-tests"
NOW = datetime(2030, 3, 15, 8, 0, tzinfo=timezone.utc)
RULES = {"event": "RoundPlayed", "who": "CustomField1", "outcome": "CustomField3",
         "sides": [{"name": "Kaiju", "prefix": "Kaiju "}, {"name": "Commanders", "prefix": "Commander against "}]}
GAME = {"universe": 7, "place": 8, "name": "Test game", "results": RULES,
        "counts": [{"event": "PlaneFlown", "label": "Planes flown"}]}


def answer(*series):
    """What Roblox sends back: (dimension values, {day: value}) per series."""
    return json.dumps({"path": "p", "done": True, "response": {"values": [
        {"breakdowns": [{"dimension": "d", "value": v} for v in values],
         "dataPoints": [{"time": f"{day}T00:00:00+00:00", "value": value} for day, value in points.items()]}
        for values, points in series]}}).encode()


class FakeRoblox:
    def __init__(self, **rows):
        self.rows, self.fail = rows, None

    def query(self, universe, metric, start, end, granularity="OneDay", breakdown=(), event=None):
        if self.fail:
            raise server.RobloxError(self.fail)
        return self.rows.get(event or (metric if granularity == "OneDay" else metric + granularity), [])


class DayTests(unittest.TestCase):
    def days(self, now=NOW, players=(), visits=(), hours=(), shown=()):
        return {d["day"]: d for d in server.day_list(now, list(players), list(visits), list(hours), list(shown))}

    def test_a_day_roblox_has_not_released_is_pending_not_zero(self):
        days = self.days(players=[(("Returning",), {"2030-03-13": 2})])
        self.assertTrue(days["2030-03-14"]["pending"])
        self.assertFalse(days["2030-03-13"]["pending"])
        self.assertEqual(days["2030-03-13"]["returning"], 2)

    def test_a_quiet_day_before_a_released_day_is_a_real_zero(self):
        day = self.days(players=[(("New",), {"2030-03-13": 1})])["2030-03-12"]
        self.assertFalse(day["pending"])
        self.assertEqual((day["new"], day["returning"], day["visits"]), (0, 0, {}))

    def test_after_two_days_of_silence_nobody_played(self):
        days = self.days(players=[(("New",), {"2030-03-10": 1})])
        self.assertFalse(days["2030-03-12"]["pending"])
        self.assertTrue(days["2030-03-13"]["pending"])

    def test_being_shown_on_roblox_does_not_release_the_day(self):
        days = self.days(players=[(("New",), {"2030-03-13": 1})], shown=[((), {"2030-03-14": 5})])
        self.assertTrue(days["2030-03-14"]["pending"])

    def test_covers_four_weeks_up_to_yesterday(self):
        days = sorted(self.days())
        self.assertEqual((len(days), days[0], days[-1]), (28, "2030-02-15", "2030-03-14"))

    def test_last_new_player(self):
        rows = [(("New",), {"2030-01-02": 1, "2030-02-03": 2}), (("Returning",), {"2030-03-13": 4})]
        self.assertEqual(server.last_new(rows), "2030-02-03")
        self.assertIsNone(server.last_new([(("Returning",), {"2030-03-13": 4})]))


class ResultTests(unittest.TestCase):
    def test_each_result_counts_for_the_side_that_won(self):
        found = server.results(RULES, [
            (("Kaiju Tecton", "Won"), {"2030-03-13": 2}),
            (("Kaiju Tecton", "Lost"), {"2030-03-13": 1}),
            (("Commander against Tecton", "Lost"), {"2030-03-13": 4}),
            (("Commander against Tecton", "Won"), {"2030-03-13": 8}),
            ((server.NO_VALUE, server.NO_VALUE), {"2030-03-13": 5}),
            (("Somebody else", "Won"), {"2030-03-13": 9}),
        ])
        self.assertEqual(found, [
            {"day": "2030-03-13", "kind": "unknown", "name": "", "wins": [5, 0]},
            {"day": "2030-03-13", "kind": "who", "name": "Tecton", "wins": [6, 9]}])


class ApiTests(unittest.TestCase):
    def ask(self, *replies):
        calls, waits, queue = [], [], list(replies)

        def http(url, headers=None, body=None):
            calls.append((url, headers, json.loads(body) if body else None))
            return queue.pop(0)

        roblox = server.Roblox(KEY, http=http, sleep=waits.append)
        return calls, lambda: roblox.query(7, "Visits", NOW, NOW, breakdown=("Platform",), event="E")

    def test_asks_the_documented_question(self):
        calls, run = self.ask((200, answer((("Tablet",), {"2030-03-13": 3}))))
        self.assertEqual(run(), [(("Tablet",), {"2030-03-13": 3})])
        url, headers, body = calls[0]
        self.assertEqual(url, "https://apis.roblox.com/analytics-query-api/v1/universes/7/metrics")
        self.assertEqual(headers["x-api-key"], KEY)
        self.assertEqual(body["breakdown"], ["Platform"])
        self.assertEqual(body["filter"], [{"dimension": "CustomEventName", "values": ["E"], "operation": "In"}])

    def test_waits_for_a_slow_answer(self):
        slow = json.dumps({"path": "v1/universes/7/operations/metrics/x", "done": False}).encode()
        calls, run = self.ask((202, slow), (200, answer()))
        self.assertEqual(run(), [])
        self.assertEqual(calls[1][0], "https://apis.roblox.com/analytics-query-api/v1/universes/7/operations/metrics/x")
        self.assertIsNone(calls[1][2])

    def test_tries_again_when_roblox_is_busy_then_gives_up(self):
        calls, run = self.ask((429, b""), (503, b""), (200, answer()))
        self.assertEqual(run(), [])
        _, run = self.ask(*[(503, b"")] * 9)
        with self.assertRaisesRegex(server.RobloxError, "busy"):
            run()

    def test_a_refused_key_is_said_plainly_without_the_key(self):
        _, run = self.ask((401, b"Invalid API Key"))
        with self.assertRaisesRegex(server.RobloxError, "did not accept the key") as caught:
            run()
        self.assertNotIn(KEY, str(caught.exception))


class PageTests(unittest.TestCase):
    def setUp(self):
        self.roblox = FakeRoblox(DailyActiveUsers=[(("New",), {"2030-03-13": 1})], DailyActiveUsersNone=[((), {"2030-02-15": 6})],
                                 RoundPlayed=[(("Kaiju Tecton", "Won"), {"2030-03-13": 2})], PlaneFlown=[((), {"2030-03-13": 3})])
        self.board = server.Board([GAME], self.roblox, http=lambda *_: (404, b""), clock=lambda: NOW)
        web = ThreadingHTTPServer(("127.0.0.1", 0), server.handler(self.board))
        threading.Thread(target=web.serve_forever, daemon=True).start()
        self.addCleanup(web.server_close)
        self.addCleanup(web.shutdown)
        self.base = f"http://127.0.0.1:{web.server_port}"

    def get(self, path):
        with urllib.request.urlopen(self.base + path, timeout=5) as reply:
            return reply.headers, reply.read()

    def numbers(self):
        return json.loads(self.get("/api/numbers")[1])["games"][0]

    def test_serves_every_file_the_page_needs(self):
        for path, kind in (("/", "text/html"), ("/app.js", "text/javascript"), ("/style.css", "text/css"),
                           ("/atkinson-next.woff2", "font/woff2"), ("/healthz", "text/plain")):
            headers, body = self.get(path)
            self.assertTrue(headers["Content-Type"].startswith(kind), path)
            self.assertTrue(body, path)
            self.assertIn("default-src 'none'", headers["Content-Security-Policy"])

    def test_nothing_else_is_served(self):
        for path in ("/server.py", "/games.json", "/../server.py", "/static/index.html", "/icon/7", "/icon/x"):
            with self.assertRaises(urllib.error.HTTPError, msg=path) as caught:
                self.get(path)
            self.assertEqual(caught.exception.code, 404)
            caught.exception.close()

    def test_numbers_before_and_after_the_first_check(self):
        self.assertIsNone(self.numbers()["numbers"])
        self.assertTrue(self.board.refresh())
        game = self.numbers()
        self.assertEqual(game["checked"], "2030-03-15T08:00:00Z")
        self.assertEqual(game["numbers"]["people"], {"14": 6, "28": 6})
        self.assertEqual(game["numbers"]["lastNew"], "2030-03-13")
        self.assertEqual(game["numbers"]["counts"], [{"label": "Planes flown", "days": {"2030-03-13": 3}}])

    def test_keeps_the_last_good_numbers_when_roblox_fails(self):
        self.board.refresh()
        self.roblox.fail = "Roblox could not be reached."
        self.assertFalse(self.board.refresh())
        game = self.numbers()
        self.assertEqual(game["problem"], "Roblox could not be reached.")
        self.assertEqual(game["numbers"]["lastNew"], "2030-03-13")

    def test_a_game_without_extras_still_works(self):
        numbers = server.read_game(self.roblox, {"universe": 1, "name": "Plain"}, NOW)
        self.assertEqual((numbers["sides"], numbers["results"], numbers["counts"]), ([], [], []))


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.service = yaml.safe_load((ROOT / "compose.yaml").read_text())["services"]["roblox-dashboard"]

    def test_private_hardened_and_bounded(self):
        self.assertNotIn("ports", self.service)
        self.assertNotIn("volumes", self.service)
        self.assertEqual(self.service["cap_drop"], ["ALL"])
        self.assertTrue(self.service["read_only"])
        self.assertIn("no-new-privileges:true", self.service["security_opt"])
        self.assertIn("mem_limit", self.service)

    def test_the_key_comes_from_dockhand_only(self):
        self.assertEqual(self.service["environment"]["ROBLOX_API_KEY"], "${ROBLOX_API_KEY:?Roblox API key required}")

    def test_the_games_list_is_usable(self):
        games = json.loads((ROOT / "app" / "games.json").read_text())
        self.assertEqual(len({game["universe"] for game in games}), len(games))
        for game in games:
            self.assertIsInstance(game["universe"], int)
            self.assertTrue(game["name"])
            for count in game.get("counts", []):
                self.assertEqual(set(count), {"event", "label"})


if __name__ == "__main__":
    unittest.main()
