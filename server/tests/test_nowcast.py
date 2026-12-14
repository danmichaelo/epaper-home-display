import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import aiohttp
import pytest
from aiohttp import web

from epaper_server import nowcast as nowcast_mod
from epaper_server.nowcast import Nowcast, NowcastClient, parse_nowcast
from epaper_server.render import draw_precipitation, render_dashboard

SAMPLE = json.loads((Path(__file__).parent / "data" / "nowcast.json").read_text())
SAMPLE_START = datetime(2026, 12, 14, 15, 45, tzinfo=UTC)


def test_parse_sample():
    nc = parse_nowcast(SAMPLE)
    assert nc.radar_ok
    assert len(nc.steps) == 23
    assert nc.steps[0] == (SAMPLE_START, 0.4)
    assert nc.steps[1][0] - nc.steps[0][0] == timedelta(minutes=5)


def test_parse_radar_unavailable():
    payload = json.loads(json.dumps(SAMPLE))
    payload["properties"]["meta"]["radar_coverage"] = "temporarily unavailable"
    assert not parse_nowcast(payload).radar_ok


async def test_client_caches_and_sends_if_modified_since(aiohttp_server, monkeypatch):
    monkeypatch.setattr(nowcast_mod, "MIN_REFRESH_SECONDS", 0)
    seen: list[dict] = []

    async def handler(request: web.Request) -> web.Response:
        seen.append({"ims": request.headers.get("If-Modified-Since"), "query": dict(request.query)})
        headers = {
            "Expires": "Mon, 14 Dec 2026 15:00:00 GMT",  # already expired: refetch every time
            "Last-Modified": "Mon, 14 Dec 2026 14:59:00 GMT",
        }
        if request.headers.get("If-Modified-Since"):
            return web.Response(status=304, headers=headers)
        return web.json_response(SAMPLE, headers=headers)

    app = web.Application()
    app.router.add_get("/nowcast", handler)
    server = await aiohttp_server(app)

    async with aiohttp.ClientSession() as session:
        client = NowcastClient(session, 59.912345678, 10.75, "test-agent/1.0", url=str(server.make_url("/nowcast")))
        first = await client.get()
        second = await client.get()

    assert first is second  # the 304 kept the cached value
    assert seen[0]["ims"] is None
    assert seen[1]["ims"] == "Mon, 14 Dec 2026 14:59:00 GMT"
    assert seen[0]["query"] == {"lat": "59.9123", "lon": "10.7500"}  # at most 4 decimals


async def test_client_respects_expires(aiohttp_server):
    calls = 0

    async def handler(_request: web.Request) -> web.Response:
        nonlocal calls
        calls += 1
        return web.json_response(SAMPLE, headers={"Expires": "Fri, 01 Jan 2100 00:00:00 GMT"})

    app = web.Application()
    app.router.add_get("/nowcast", handler)
    server = await aiohttp_server(app)

    async with aiohttp.ClientSession() as session:
        client = NowcastClient(session, 59.91, 10.75, "test-agent/1.0", url=str(server.make_url("/nowcast")))
        await client.get()
        await client.get()
    assert calls == 1


async def test_client_raises_but_keeps_cache_on_error(aiohttp_server, monkeypatch):
    monkeypatch.setattr(nowcast_mod, "MIN_REFRESH_SECONDS", 0)
    responses = [web.json_response(SAMPLE), web.Response(status=500)]

    async def handler(_request: web.Request) -> web.Response:
        return responses.pop(0)

    app = web.Application()
    app.router.add_get("/nowcast", handler)
    server = await aiohttp_server(app)

    async with aiohttp.ClientSession() as session:
        client = NowcastClient(session, 59.91, 10.75, "test-agent/1.0", url=str(server.make_url("/nowcast")))
        first = await client.get()
        with pytest.raises(aiohttp.ClientResponseError):
            await client.get()
    assert client.cached is first


def _graph_pixels(nc: Nowcast | None, now: datetime, error: str | None = None) -> bytes:
    from PIL import Image, ImageDraw

    image = Image.new("1", (440, 170), 1)
    draw_precipitation(ImageDraw.Draw(image), (0, 0, 440, 170), now, nc, error)
    return image.tobytes()


def test_graph_shows_bars_for_rain_and_differs_from_dry():
    now = SAMPLE_START + timedelta(minutes=1)
    rainy = parse_nowcast(SAMPLE)
    dry = Nowcast(rainy.updated_at, True, tuple((t, 0.0) for t, _ in rainy.steps))
    assert _graph_pixels(rainy, now) != _graph_pixels(dry, now)


def test_graph_handles_missing_and_unavailable_data():
    now = SAMPLE_START
    rainy = parse_nowcast(SAMPLE)
    unavailable = Nowcast(rainy.updated_at, False, rainy.steps)
    # Neither may raise, and they show different messages.
    assert _graph_pixels(None, now, "timeout") != _graph_pixels(unavailable, now)


def test_dashboard_with_nowcast_is_black_and_white():
    image = render_dashboard(SAMPLE_START, None, "offline", parse_nowcast(SAMPLE), None)
    assert len(image.getcolors()) == 2
