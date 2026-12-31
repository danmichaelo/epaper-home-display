"""HTTP server: serves the current frame and re-renders it on a schedule."""

import asyncio
import io
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from zoneinfo import ZoneInfo

import aiohttp
from aiohttp import web

from .departures import QuayDepartures, QuaySpec, fetch_departures
from .device import call_action
from .frame import FRAME_SIZE, frame_etag, frame_to_image, from_panel, image_to_frame, to_panel
from .nowcast import Nowcast, NowcastClient
from .render import render_dashboard
from .weather import Weather, fetch_weather

_LOGGER = logging.getLogger(__name__)


@dataclass
class Config:
    port: int = 8080
    timezone: str = "Europe/Oslo"
    render_interval: int = 60  # seconds
    weather_interval: int = 900  # seconds
    latitude: float | None = None
    longitude: float | None = None
    device_host: str | None = None
    device_key: str | None = None
    # MET Norway requires a User-Agent identifying the app and a way to contact you.
    met_user_agent: str = "epaper-experiment/0.1"
    # Entur quays to show departures for; empty = no departures panel.
    quays: tuple[QuaySpec, ...] = ()
    # Entur requires an ET-Client-Name header, "<company>-<application>".
    entur_client_name: str = "private-epaper_experiment"
    # Credit MET Norway and Entur on the display. Their licences require it when
    # the display is shared or public; a private one at home can turn it off.
    show_credits: bool = True
    # How far the panel is turned clockwise from landscape: 90 or 270 degrees.
    rotation: int = 90


@dataclass
class FrameState:
    rotation: int = Config.rotation  # for the upright preview
    frame: bytes = bytes(FRAME_SIZE)
    etag: str = field(default_factory=lambda: frame_etag(bytes(FRAME_SIZE)))

    def set(self, frame: bytes) -> bool:
        """Store a frame; returns whether it differs from the current one."""
        if frame == self.frame:
            return False
        self.frame = frame
        self.etag = frame_etag(frame)
        return True


STATE_KEY = web.AppKey("state", FrameState)


async def handle_frame_bin(request: web.Request) -> web.StreamResponse:
    state = request.app[STATE_KEY]
    headers = {"ETag": state.etag, "Cache-Control": "no-cache"}
    if state.etag in request.headers.get("If-None-Match", ""):
        return web.Response(status=304, headers=headers)
    return web.Response(body=state.frame, content_type="application/octet-stream", headers=headers)


async def handle_frame_png(request: web.Request) -> web.Response:
    state = request.app[STATE_KEY]
    buf = io.BytesIO()
    from_panel(frame_to_image(state.frame), state.rotation).save(buf, format="PNG")
    return web.Response(body=buf.getvalue(), content_type="image/png", headers={"Cache-Control": "no-cache"})


async def handle_index(_request: web.Request) -> web.Response:
    html = (
        "<!doctype html><title>e-paper frame</title>"
        "<body style='background:#888;margin:2em'>"
        "<img src='/frame.png' style='border:1px solid #000;max-width:100%'>"
        "<script>setInterval(()=>{document.images[0].src='/frame.png?'+Date.now()},10000)</script>"
    )
    return web.Response(text=html, content_type="text/html")


def create_app(state: FrameState | None = None) -> web.Application:
    app = web.Application()
    app[STATE_KEY] = state or FrameState()
    app.router.add_get("/", handle_index)
    app.router.add_get("/frame.bin", handle_frame_bin)
    app.router.add_get("/frame.png", handle_frame_png)
    return app


class Renderer:
    """Re-renders the frame every render_interval and notifies the device on changes."""

    def __init__(
        self,
        config: Config,
        state: FrameState,
        session: aiohttp.ClientSession,
        notify: Callable[[], Awaitable[None]] | None,
    ) -> None:
        self._config = config
        self._state = state
        self._session = session
        self._notify = notify
        self._tz = ZoneInfo(config.timezone)
        self._weather: Weather | None = None
        self._weather_error: str | None = None
        self._weather_fetched: float | None = None
        self._nowcast_client: NowcastClient | None = None
        if config.latitude is not None and config.longitude is not None:
            self._nowcast_client = NowcastClient(session, config.latitude, config.longitude, config.met_user_agent)
        self._nowcast_error: str | None = None
        self._departures: tuple[QuayDepartures, ...] | None = None
        self._departures_error: str | None = None

    async def _refresh_weather(self) -> None:
        cfg = self._config
        if cfg.latitude is None or cfg.longitude is None:
            return
        loop = asyncio.get_running_loop()
        if self._weather_fetched is not None and loop.time() - self._weather_fetched < cfg.weather_interval:
            return
        try:
            self._weather = await fetch_weather(self._session, cfg.latitude, cfg.longitude)
            self._weather_error = None
        except Exception as err:  # noqa: BLE001 - keep the last good value on any failure
            _LOGGER.warning("Weather fetch failed: %s", err)
            self._weather_error = str(err) or type(err).__name__
        self._weather_fetched = loop.time()

    async def _refresh_nowcast(self) -> Nowcast | None:
        if self._nowcast_client is None:
            return None
        try:
            nowcast = await self._nowcast_client.get()  # cached until MET's Expires
            self._nowcast_error = None
            return nowcast
        except Exception as err:  # noqa: BLE001 - keep showing the last good nowcast
            _LOGGER.warning("Nowcast fetch failed: %s", err)
            self._nowcast_error = str(err) or type(err).__name__
            return self._nowcast_client.cached

    async def _refresh_departures(self) -> None:
        # Fetched on every render (once a minute by default), so countdowns
        # follow real-time delays. Entur's limits allow far more.
        cfg = self._config
        if not cfg.quays:
            return
        try:
            self._departures = await fetch_departures(self._session, cfg.quays, cfg.entur_client_name)
            self._departures_error = None
        except Exception as err:  # noqa: BLE001 - keep the last good departures
            _LOGGER.warning("Departures fetch failed: %s", err)
            self._departures_error = str(err) or type(err).__name__

    async def render_once(self) -> bool:
        await self._refresh_weather()
        nowcast = await self._refresh_nowcast()
        await self._refresh_departures()
        departures = self._departures
        if departures is None and self._config.quays:
            departures = ()  # configured but never fetched: show "unavailable"
        image = render_dashboard(
            datetime.now(self._tz),
            self._weather,
            self._weather_error,
            nowcast,
            self._nowcast_error,
            departures,
            self._departures_error,
            self._config.show_credits,
        )
        changed = self._state.set(image_to_frame(to_panel(image, self._config.rotation)))
        if changed:
            _LOGGER.info("New frame %s", self._state.etag)
            if self._notify is not None:
                try:
                    await self._notify()
                except Exception as err:  # noqa: BLE001 - the device also polls, so not fatal
                    _LOGGER.warning("Could not notify device: %s", err)
        return changed

    async def run(self) -> None:
        interval = self._config.render_interval
        while True:
            try:
                await self.render_once()
            except Exception:
                _LOGGER.exception("Render failed")
            # Wake just after the next interval boundary (e.g. the start of a minute).
            now = datetime.now(self._tz).timestamp()
            await asyncio.sleep(interval - (now % interval) + 0.5)


async def serve(config: Config) -> None:
    state = FrameState(rotation=config.rotation)
    app = create_app(state)

    notify = None
    if config.device_host and config.device_key:
        host, key = config.device_host, config.device_key

        async def notify() -> None:
            await call_action(host, key, "fetch_now")

    else:
        _LOGGER.info("No device configured; the device will pick up frames when it polls")

    async with aiohttp.ClientSession() as session:
        renderer = Renderer(config, state, session, notify)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "0.0.0.0", config.port)
        await site.start()
        _LOGGER.info("Serving on http://0.0.0.0:%d (preview: /, frame: /frame.bin)", config.port)
        try:
            await renderer.run()
        finally:
            await runner.cleanup()
