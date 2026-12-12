"""Deterministic fakes for qualification scenarios: external HTTP APIs, clock, randomness."""

import datetime as real_datetime
import json
import random
import types
from collections.abc import Callable
from dataclasses import dataclass, field

import requests

from app.routers import dday
from modules import codex_reset, commute_manager, features_hub, laftel, random_based, web_based
from tests.test_codex_reset import _forecast_response, _history_response
from tests.test_laftel import SAMPLE_SCHEDULE

# Monday 2026-12-07 08:30 KST. Modules call naive now() (server runs in KST) or now(TIMEZONE).
FROZEN_NOW = real_datetime.datetime(
    2026, 12, 7, 8, 30, 0, tzinfo=real_datetime.timezone(real_datetime.timedelta(hours=9))
)

SPOTIFY_TRACK_ID = "A" * 22


def _spotify_track() -> dict:
    return {
        "id": SPOTIFY_TRACK_ID,
        "name": "Stub Song",
        "artists": [{"name": "Stub Artist"}],
        "album": {
            "name": "Stub Album",
            "release_date": "2026-01-01",
            "images": [{"url": "https://i.scdn.co/image/stub", "width": 640, "height": 640}],
        },
        "duration_ms": 201000,
        "explicit": False,
        "external_urls": {"spotify": f"https://open.spotify.com/track/{SPOTIFY_TRACK_ID}"},
    }


# (method, url prefix) -> JSON payload. Order matters: first prefix match wins.
DEFAULT_ROUTES: list[tuple[str, str, object]] = [
    ("GET", "http://openapi.seoul.go.kr:8088/", {"WPOSInformationTime": {"row": [{"WATT": "7.3"}]}}),
    (
        "GET",
        "https://dapi.kakao.com/v2/search/web?",
        {
            "documents": [
                {
                    "title": "<b>성심당</b> 튀김소보로",
                    "contents": "대전 <b>성심당</b>의 대표 메뉴",
                    "url": "https://namu.wiki/w/성심당",
                },
                {"title": "두 번째 결과", "contents": "설명", "url": "https://example.com/second"},
            ]
        },
    ),
    (
        "GET",
        "https://dapi.kakao.com/v2/local/geo/coord2address.json?",
        {"documents": [{"address": {"address_name": "대전 중구 은행동"}}]},
    ),
    (
        "GET",
        "https://api.openweathermap.org/data/2.5/weather?",
        {"weather": [{"description": "맑음"}], "main": {"temp": 280.15, "feels_like": 278.15, "humidity": 55}},
    ),
    ("GET", "https://laftel.net/api/search/v2/daily/", SAMPLE_SCHEDULE),
    ("GET", "https://laftel.net/api/home/v1/recommend/ranking", SAMPLE_SCHEDULE[:2]),
    ("GET", "https://laftel.net/api/search/v3/keyword/", {"count": 1, "results": SAMPLE_SCHEDULE[:1]}),
    (
        "POST",
        "https://accounts.spotify.com/api/token",
        {"access_token": "stub", "token_type": "Bearer", "expires_in": 3600},
    ),
    ("GET", "https://api.spotify.com/v1/search", {"tracks": {"items": [_spotify_track()]}}),
    ("GET", f"https://api.spotify.com/v1/tracks/{SPOTIFY_TRACK_ID}", _spotify_track()),
    ("GET", "https://resetbeacon.com/api/forecast", _forecast_response()),
    ("GET", "https://resetbeacon.com/api/history", _history_response()),
    (
        "GET",
        "https://rssf.stub/feed/",
        {
            "date": "20261207",
            "hour": 7,
            "entries": [
                {"title": "첫 번째 기사", "link": "https://news.example/1"},
                {"title": "두 번째 기사", "link": "https://news.example/2"},
            ],
        },
    ),
]
RSSF_STUB_URL = "https://rssf.stub"


@dataclass
class FakeHttp:
    """Replaces requests.get/post. Unrouted URLs fail like an unreachable host."""

    routes: list[tuple[str, str, object]] = field(default_factory=lambda: list(DEFAULT_ROUTES))
    requests_made: list[tuple[str, str]] = field(default_factory=list)

    def install(self, monkeypatch):
        monkeypatch.setattr(requests, "get", self._handler("GET"))
        monkeypatch.setattr(requests, "post", self._handler("POST"))
        return self

    def _handler(self, method: str) -> Callable:
        def handle(url, params=None, **_kwargs):
            if params:
                url = requests.Request(method, url, params=params).prepare().url
            self.requests_made.append((method, url))
            for route_method, prefix, payload in self.routes:
                if route_method == method and url.startswith(prefix):
                    return self._response(url, payload)
            raise requests.ConnectionError(f"no fake route for {method} {url}")

        return handle

    @staticmethod
    def _response(url: str, payload) -> requests.Response:
        response = requests.Response()
        response.status_code = 200
        response.url = url
        response.headers["Content-Type"] = "application/json"
        response._content = json.dumps(payload, ensure_ascii=False).encode()
        response.encoding = "utf-8"
        return response


class _FrozenDatetime(real_datetime.datetime):
    @classmethod
    def now(cls, tz=None):
        if tz is None:
            return FROZEN_NOW.replace(tzinfo=None)
        return FROZEN_NOW.astimezone(tz)

    @classmethod
    def today(cls):
        return cls.now()


def freeze_clock(monkeypatch):
    shim = types.ModuleType("datetime")
    shim.__dict__.update(real_datetime.__dict__)
    shim.datetime = _FrozenDatetime
    for module in (features_hub, dday, commute_manager, laftel, web_based):
        monkeypatch.setattr(module, "datetime", shim)
    # codex_reset does `from datetime import datetime`.
    monkeypatch.setattr(codex_reset, "datetime", _FrozenDatetime)


def seed_random(monkeypatch, seed: int = 20261207):
    monkeypatch.setattr(random_based, "random", random.Random(seed))
