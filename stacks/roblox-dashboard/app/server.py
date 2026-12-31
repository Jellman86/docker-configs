"""Roblox games dashboard: asks Roblox for each game's numbers once an hour and
shows them on one page.

Standard library only. Nothing is stored: Roblox keeps the history, so a restart
simply asks again. The key is read from ROBLOX_API_KEY, is sent to Roblox only,
and never appears in the page, the JSON or the log.
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
API = "https://apis.roblox.com/analytics-query-api/"
ICONS = "https://thumbnails.roblox.com/v1/games/icons?size=256x256&format=Png&isCircular=false&universeIds="
NO_VALUE = "RAQI_RESERVED_DIMENSION_VALUES_NO_VALUE"
SPANS = (14, 28)
LOOKBACK_DAYS = 365  # how far back to search for the last new player
# A day's figures have been arriving between the next morning and the next
# evening. Two full days after a day ends, "no rows" means nobody played.
PENDING = timedelta(days=2)
STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
    "/atkinson-next.woff2": ("atkinson-next.woff2", "font/woff2"),
}


class RobloxError(Exception):
    """A problem worth telling the reader about, in plain words."""


def _http(url: str, headers: dict | None = None, body: bytes | None = None) -> tuple[int, bytes]:
    request = urllib.request.Request(url, data=body, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=30) as reply:
            return reply.status, reply.read()
    except urllib.error.HTTPError as error:
        return error.code, error.read()
    except OSError as error:
        raise RobloxError("Roblox could not be reached.") from error


class Roblox:
    """The analytics API. Slow queries answer 202 and are asked about again."""

    def __init__(self, key: str, http=_http, sleep=time.sleep):
        self._headers = {"x-api-key": key, "Content-Type": "application/json"}
        self._http = http
        self._sleep = sleep

    def query(self, universe: int, metric: str, start: datetime, end: datetime,
              granularity: str = "OneDay", breakdown: tuple = (), event: str | None = None) -> list:
        """Rows of (dimension values, {day: value})."""
        body: dict = {"metric": metric, "granularity": granularity,
                      "startTime": _stamp(start), "endTime": _stamp(end)}
        if breakdown:
            body["breakdown"] = list(breakdown)
        if event:
            body["filter"] = [{"dimension": "CustomEventName", "values": [event], "operation": "In"}]
        url, payload = f"{API}v1/universes/{universe}/metrics", json.dumps(body).encode()
        busy = 0
        for _ in range(30):
            status, raw = self._http(url, self._headers, payload)
            if status == 429 or status >= 500:
                busy += 1
                if busy > 4:
                    raise RobloxError("Roblox is busy or having trouble.")
                self._sleep(2 ** busy)
                continue
            if status in (401, 403):
                raise RobloxError("Roblox did not accept the key for this game. It may have "
                                  "expired, or it may not cover this game.")
            if status not in (200, 202):
                raise RobloxError(f"Roblox turned down a question about {metric} ({status}).")
            answer = json.loads(raw)
            if answer.get("done"):
                if "error" in answer:
                    raise RobloxError(f"Roblox turned down a question about {metric}.")
                return [(tuple(b["value"] for b in series["breakdowns"]),
                         {point["time"][:10]: point["value"] for point in series["dataPoints"]})
                        for series in answer["response"]["values"]]
            url, payload = API + answer["path"], None
            self._sleep(1.5)
        raise RobloxError("Roblox took too long to answer.")


def _stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def _day(moment: datetime) -> datetime:
    return moment.replace(hour=0, minute=0, second=0, microsecond=0)


def day_list(now: datetime, players: list, visits: list, hours: list, shown: list) -> list[dict]:
    """One entry a day up to yesterday. Days Roblox has not released yet are
    marked "pending", so that a missing figure never looks like a zero."""
    today = _day(now)
    # "shown" can turn up before the rest, so it does not count as released.
    released = {day for rows in (players, visits, hours) for _, points in rows for day in points}
    latest = max(released, default="")
    days = []
    for back in range(SPANS[-1], 0, -1):
        moment = today - timedelta(days=back)
        day = moment.date().isoformat()
        waiting = day > latest and now < moment + timedelta(days=1) + PENDING

        def split(rows: list) -> dict:
            return {values[0]: points[day] for values, points in rows if points.get(day)}

        kinds = split(players)
        days.append({
            "day": day,
            "pending": waiting,
            "new": int(kinds.get("New", 0)),
            "returning": int(kinds.get("Returning", 0)),
            "visits": {name: int(value) for name, value in split(visits).items()},
            "hours": {name: round(value, 4) for name, value in split(hours).items()},
            "shown": int(sum(points.get(day, 0) for _, points in shown)),
        })
    return days


def last_new(players: list) -> str | None:
    """The last day on which somebody played for the first time."""
    return max((day for values, points in players if values == ("New",)
                for day, value in points.items() if value), default=None)


def results(rules: dict, rows: list) -> list[dict]:
    """Wins for each side, by day. A game reports one result per player, from
    that player's point of view, so "Commander against X / Lost" is a win for X."""
    sides = rules["sides"]
    tally: dict = {}

    def add(day: str, kind: str, name: str, winner: int, value: float) -> None:
        entry = tally.setdefault((day, kind, name), [0, 0])
        entry[winner] += int(value)

    for (who, outcome), points in rows:
        if who == NO_VALUE or outcome == NO_VALUE:
            for day, value in points.items():
                tally.setdefault((day, "unknown", ""), [0, 0])[0] += int(value)
            continue
        side = next((n for n, s in enumerate(sides) if who.startswith(s["prefix"])), None)
        if side is None:
            continue
        winner = side if outcome == "Won" else 1 - side
        for day, value in points.items():
            add(day, "who", who[len(sides[side]["prefix"]):], winner, value)
    return [{"day": day, "kind": kind, "name": name, "wins": wins}
            for (day, kind, name), wins in sorted(tally.items())]


def read_game(roblox, game: dict, now: datetime) -> dict:
    """Everything the page shows about one game."""
    universe, today = game["universe"], _day(now)
    end, first = today + timedelta(days=1), today - timedelta(days=SPANS[-1])
    rules, counts = game.get("results"), game.get("counts", [])
    asks = {
        "players": ("DailyActiveUsers", today - timedelta(days=LOOKBACK_DAYS), {"breakdown": ("IsNewUser",)}),
        "visits": ("Visits", first, {"breakdown": ("Platform",)}),
        "hours": ("TotalPlayTimeHours", first, {"breakdown": ("Platform",)}),
        "shown": ("UniqueUsersWithImpressions", first, {}),
    }
    for span in SPANS:
        asks[f"people{span}"] = ("DailyActiveUsers", today - timedelta(days=span), {"granularity": "None"})
    if rules:
        asks["who"] = ("CustomEventCount", first,
                       {"breakdown": (rules["who"], rules["outcome"]), "event": rules["event"]})
    for count in counts:
        asks["count:" + count["event"]] = ("CustomEventCount", first, {"event": count["event"]})

    def ask(item):
        name, (metric, start, extra) = item
        return name, roblox.query(universe, metric, start, end, **extra)

    with ThreadPoolExecutor(3) as pool:
        got = dict(pool.map(ask, asks.items()))
    return {
        "days": day_list(now, got["players"], got["visits"], got["hours"], got["shown"]),
        "lastNew": last_new(got["players"]),
        "people": {str(span): int(sum(v for _, points in got[f"people{span}"] for v in points.values()))
                   for span in SPANS},
        "sides": [side["name"] for side in rules["sides"]] if rules else [],
        "results": results(rules, got["who"]) if rules else [],
        "counts": [{"label": count["label"],
                    "days": {day: int(value) for _, points in got["count:" + count["event"]]
                             for day, value in points.items()}} for count in counts],
    }


class Board:
    """Holds the latest numbers and keeps the last good ones when Roblox fails."""

    def __init__(self, games: list[dict], roblox, http=_http, every: int = 3600,
                 clock=lambda: datetime.now(timezone.utc)):
        self.games, self.roblox, self.http, self.every, self.clock = games, roblox, http, every, clock
        self._lock = threading.Lock()
        self._state = {game["universe"]: {"checked": None, "problem": None, "numbers": None} for game in games}
        self._icons: dict[int, bytes] = {}
        self._next: str | None = None

    def refresh(self) -> bool:
        good = True
        for game in self.games:
            universe = game["universe"]
            try:
                numbers, problem = read_game(self.roblox, game, self.clock()), None
            except RobloxError as error:
                numbers, problem = None, str(error)
            except (KeyError, TypeError, ValueError, IndexError) as error:
                numbers, problem = None, "Roblox answered in a way this page does not understand."
                print(f"{game['name']}: unexpected answer: {type(error).__name__}", flush=True)
            with self._lock:
                state = self._state[universe]
                state["problem"] = problem
                if numbers:
                    state["numbers"], state["checked"] = numbers, _stamp(self.clock())
            print(f"{game['name']}: {problem or 'numbers read'}", flush=True)
            good = good and problem is None
            if universe not in self._icons:
                self._fetch_icon(universe)
        wait = self.every if good else min(self.every, 600)
        with self._lock:
            self._next = _stamp(self.clock() + timedelta(seconds=wait))
        return good

    def _fetch_icon(self, universe: int) -> None:
        try:
            status, raw = self.http(ICONS + str(universe))
            url = json.loads(raw)["data"][0]["imageUrl"] if status == 200 else ""
            if url.startswith("https://tr.rbxcdn.com/"):
                status, image = self.http(url)
                if status == 200 and image[:8] == b"\x89PNG\r\n\x1a\n":
                    self._icons[universe] = image
        except (RobloxError, KeyError, IndexError, TypeError, ValueError):
            pass  # The page draws a plain block instead.

    def icon(self, universe: int) -> bytes | None:
        return self._icons.get(universe)

    def view(self) -> dict:
        with self._lock:
            return {"next": self._next, "spans": list(SPANS), "games": [
                {"id": game["universe"], "name": game["name"], "place": game.get("place"),
                 "icon": game["universe"] in self._icons, **self._state[game["universe"]]}
                for game in self.games]}

    def run(self, stop: threading.Event) -> None:
        while not stop.is_set():
            stop.wait(self.every if self.refresh() else min(self.every, 600))


def handler(board: Board):
    files = {path: ((HERE / "static" / name).read_bytes(), kind) for path, (name, kind) in STATIC.items()}

    class Page(BaseHTTPRequestHandler):
        server_version, sys_version = "games", ""

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path in files:
                self._send(200, *files[path])
            elif path == "/api/numbers":
                self._send(200, json.dumps(board.view()).encode(), "application/json")
            elif path == "/healthz":
                self._send(200, b"ok", "text/plain")
            elif path.startswith("/icon/") and path[6:].isdigit() and board.icon(int(path[6:])):
                self._send(200, board.icon(int(path[6:])), "image/png")
            else:
                self._send(404, b"Not found", "text/plain")

        do_HEAD = do_GET

        def _send(self, status: int, body: bytes, kind: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; "
                             "img-src 'self' data:; font-src 'self'; connect-src 'self'; base-uri 'none'; "
                             "form-action 'none'; frame-ancestors 'none'")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def log_message(self, *_args) -> None:
            pass

    return Page


def main() -> None:
    key = os.environ.get("ROBLOX_API_KEY", "").strip()
    if not key:
        raise SystemExit("ROBLOX_API_KEY is not set")
    games = json.loads((HERE / "games.json").read_text())
    board = Board(games, Roblox(key), every=max(15, int(os.environ.get("REFRESH_MINUTES", "60"))) * 60)
    threading.Thread(target=board.run, args=(threading.Event(),), daemon=True).start()
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8080"))), handler(board)).serve_forever()


if __name__ == "__main__":
    main()
