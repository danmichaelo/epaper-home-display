import io
from datetime import datetime

import aiohttp
import pytest
from PIL import Image

from epaper_server.app import Config, FrameState, Renderer, create_app, create_ingress_app
from epaper_server.frame import FRAME_SIZE, HEIGHT, WIDTH, image_to_frame, to_panel
from epaper_server.render import render_dashboard
from epaper_server.weather import Weather


async def test_frame_bin_and_conditional_get(aiohttp_client):
    state = FrameState()
    state.set(b"\xff" + bytes(FRAME_SIZE - 1))
    client = await aiohttp_client(create_app(state))

    resp = await client.get("/frame.bin")
    assert resp.status == 200
    assert resp.headers["Content-Length"] == str(FRAME_SIZE)
    body = await resp.read()
    assert body == state.frame
    etag = resp.headers["ETag"]

    resp = await client.get("/frame.bin", headers={"If-None-Match": etag})
    assert resp.status == 304
    assert await resp.read() == b""

    state.set(bytes(FRAME_SIZE))
    resp = await client.get("/frame.bin", headers={"If-None-Match": etag})
    assert resp.status == 200
    assert resp.headers["ETag"] != etag


async def test_frame_png_preview(aiohttp_client):
    client = await aiohttp_client(create_app())
    resp = await client.get("/frame.png")
    assert resp.status == 200
    assert (await resp.read()).startswith(b"\x89PNG")


async def test_frame_png_preview_is_upright(aiohttp_client):
    state = FrameState(rotation=90)
    state.set(image_to_frame(to_panel(Image.new("1", (HEIGHT, WIDTH), 1), 90)))
    client = await aiohttp_client(create_app(state))
    preview = Image.open(io.BytesIO(await (await client.get("/frame.png")).read()))
    assert preview.size == (HEIGHT, WIDTH)


def test_render_dashboard_is_pure_black_and_white():
    image = render_dashboard(datetime(2026, 12, 14, 9, 30), Weather(-3.4, 5.2, "Lett snø"))
    assert image.size == (HEIGHT, WIDTH)  # portrait; rotated to the panel when encoded
    assert image.mode == "1"
    assert len(image.getcolors()) == 2  # black and white, nothing else


async def test_renderer_notifies_only_on_change():
    calls = []

    async def notify():
        calls.append(1)

    state = FrameState()
    async with aiohttp.ClientSession() as session:
        renderer = Renderer(Config(), state, session, notify)
        assert await renderer.render_once() is True
        # Same minute, no weather configured: identical frame, no notification.
        changed_again = await renderer.render_once()
    assert len(calls) == (2 if changed_again else 1)


async def test_failed_notification_is_not_fatal():
    async def notify():
        raise ConnectionError("device offline")

    async with aiohttp.ClientSession() as session:
        renderer = Renderer(Config(), FrameState(), session, notify)
        assert await renderer.render_once() is True


def test_show_credits_setting(monkeypatch):
    import pytest

    from epaper_server.__main__ import config_from_env

    monkeypatch.delenv("EPAPER_SHOW_CREDITS", raising=False)
    monkeypatch.setenv("EPAPER_QUAYS_FILE", "/nonexistent/quays.toml")
    assert config_from_env().show_credits is True
    monkeypatch.setenv("EPAPER_SHOW_CREDITS", "false")
    assert config_from_env().show_credits is False
    monkeypatch.setenv("EPAPER_SHOW_CREDITS", "nope")
    with pytest.raises(ValueError, match="EPAPER_SHOW_CREDITS"):
        config_from_env()


def test_credits_line_can_be_hidden():
    from epaper_server.render import render_dashboard

    now = datetime(2026, 12, 14, 9, 30)
    with_credits = render_dashboard(now, None, show_credits=True)
    without = render_dashboard(now, None, show_credits=False)
    assert with_credits.tobytes() != without.tobytes()


def test_rotation_setting(monkeypatch):
    from epaper_server.__main__ import config_from_env

    monkeypatch.delenv("EPAPER_ROTATION", raising=False)
    monkeypatch.setenv("EPAPER_QUAYS_FILE", "/nonexistent/quays.toml")
    assert config_from_env().rotation == 90
    monkeypatch.setenv("EPAPER_ROTATION", "270")
    assert config_from_env().rotation == 270
    monkeypatch.setenv("EPAPER_ROTATION", "180")
    with pytest.raises(ValueError, match="EPAPER_ROTATION"):
        config_from_env()


async def test_preview_uses_relative_urls(aiohttp_client):
    # Behind ingress the page lives under /api/hassio_ingress/<token>/.
    client = await aiohttp_client(create_app())
    html = await (await client.get("/")).text()
    assert "src='frame.png'" in html
    assert "'/frame.png" not in html


async def test_device_port_without_preview(aiohttp_client):
    client = await aiohttp_client(create_app(FrameState(), preview=False))
    assert (await client.get("/frame.bin")).status == 200
    assert (await client.get("/frame.png")).status == 404
    assert (await client.get("/")).status == 404


async def test_ingress_app_only_answers_the_ingress_proxy(aiohttp_client):
    state = FrameState()
    others = await aiohttp_client(create_ingress_app(state, ("172.30.32.2",)))
    assert (await others.get("/")).status == 403
    assert (await others.get("/frame.png")).status == 403
    proxy = await aiohttp_client(create_ingress_app(state, ("127.0.0.1", "::1")))
    assert (await proxy.get("/frame.png")).status == 200
    assert (await proxy.get("/frame.bin")).status == 404  # the device uses the other port


async def test_healthz_reports_a_stalled_render_loop(aiohttp_client):
    state = FrameState(stale_after=300)
    client = await aiohttp_client(create_app(state))
    assert (await client.get("/healthz")).status == 200
    state.alive_at -= 301
    assert (await client.get("/healthz")).status == 503
    state.touch()
    assert (await client.get("/healthz")).status == 200
