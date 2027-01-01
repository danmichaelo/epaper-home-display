"""HTTP server: serves the current frame and re-renders it on a schedule."""

import asyncio
import io
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field, replace
from datetime import datetime
from zoneinfo import ZoneInfo

import aiohttp
from aiohttp import web
from aiohttp.typedefs import Handler
from PIL import Image

from .departures import QuayDepartures, QuaySpec, fetch_departures
from .frame import FRAME_SIZE, frame_etag, frame_to_image, from_panel, image_to_frame, to_panel
from .homeassistant import HomeAssistant
from .nowcast import Nowcast, NowcastClient
from .render import render_dashboard, render_sleep
from .sleep import SleepHours
from .weather import Weather, fetch_weather

_LOGGER = logging.getLogger(__name__)


@dataclass
class Config:
    # The device downloads /frame.bin from this port.
    port: int = 8080
    # Serve the preview (/ and /frame.png) on a port of its own, only to these
    # addresses: Home Assistant's ingress proxy, when running as an app.
    # None = serve the preview on `port` to anyone, for local development.
    ingress_port: int | None = None
    ingress_allowed: tuple[str, ...] = ("172.30.32.2",)
    timezone: str = "Europe/Oslo"
    render_interval: int = 60  # seconds
    weather_interval: int = 900  # seconds
    # Location for weather and the rain graph. Unset = from Home Assistant if
    # connected (see ha_url), otherwise no weather.
    latitude: float | None = None
    longitude: float | None = None
    # Home Assistant's REST API: the home location, message_entity and fetch_action.
    ha_url: str | None = None
    ha_token: str | None = None
    # Action that tells the device to fetch the new frame, run through Home
    # Assistant's ESPHome integration. None = the device only polls.
    fetch_action: str | None = None
    # Entity whose state replaces the departures when it isn't empty. None = no messages.
    message_entity: str | None = None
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
    # When to show the sleep screen instead of the dashboard. None = never.
    sleep: SleepHours | None = None


@dataclass
class FrameState:
    rotation: int = Config.rotation  # for the upright preview
    frame: bytes = bytes(FRAME_SIZE)
    etag: str = field(default_factory=lambda: frame_etag(bytes(FRAME_SIZE)))
    # For /healthz: when the render loop last showed it is alive (time.monotonic).
    alive_at: float = field(default_factory=time.monotonic)
    stale_after: float = 300  # seconds

    def touch(self) -> None:
        self.alive_at = time.monotonic()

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
    # Relative URLs: behind ingress, the page is served under a changing path.
    html = (
        "<!doctype html><title>e-paper frame</title>"
        "<body style='background:#888;margin:2em'>"
        "<img src='frame.png' style='border:1px solid #000;max-width:100%'>"
        "<script>setInterval(()=>{document.images[0].src='frame.png?'+Date.now()},10000)</script>"
    )
    return web.Response(text=html, content_type="text/html")


async def handle_healthz(request: web.Request) -> web.Response:
    """For the Supervisor's watchdog: 503 when the render loop has stalled."""
    state = request.app[STATE_KEY]
    age = time.monotonic() - state.alive_at
    if age > state.stale_after:
        return web.Response(status=503, text=f"render loop stalled for {age:.0f} s\n")
    return web.Response(text="ok\n")


def create_app(state: FrameState | None = None, preview: bool = True) -> web.Application:
    """The device's app: /frame.bin and /healthz, plus the preview if `preview`."""
    app = web.Application()
    app[STATE_KEY] = state or FrameState()
    app.router.add_get("/frame.bin", handle_frame_bin)
    app.router.add_get("/healthz", handle_healthz)
    if preview:
        _add_preview(app)
    return app


def create_ingress_app(state: FrameState, allowed: tuple[str, ...]) -> web.Application:
    """The preview alone, only for requests from Home Assistant's ingress proxy."""

    @web.middleware
    async def only_ingress(request: web.Request, handler: Handler) -> web.StreamResponse:
        if request.remote not in allowed:
            raise web.HTTPForbidden(text="Open the preview through Home Assistant\n")
        return await handler(request)

    app = web.Application(middlewares=[only_ingress])
    app[STATE_KEY] = state
    _add_preview(app)
    return app


def _add_preview(app: web.Application) -> None:
    app.router.add_get("/", handle_index)
    app.router.add_get("/frame.png", handle_frame_png)


class Renderer:
    """Re-renders the frame every render_interval and notifies the device on changes."""

    def __init__(
        self,
        config: Config,
        state: FrameState,
        session: aiohttp.ClientSession,
        notify: Callable[[], Awaitable[None]] | None,
        read_message: Callable[[], Awaitable[str]] | None = None,
    ) -> None:
        self._config = config
        self._state = state
        self._session = session
        self._notify = notify
        self._read_message = read_message
        self._message = ""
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

    async def _refresh_message(self) -> None:
        if self._read_message is None:
            return
        try:
            self._message = await self._read_message()
        except LookupError as err:  # the entity is gone, so its last message is too
            _LOGGER.warning("Message: %s", err)
            self._message = ""
        except Exception as err:  # noqa: BLE001 - keep the last message while Home Assistant is away
            _LOGGER.warning("Could not read the message: %s", str(err) or type(err).__name__)

    async def render_once(self) -> bool:
        """Render and store the current screen; returns whether it changed, after notifying the device."""
        sleep = self._config.sleep
        if sleep is not None and datetime.now(self._tz).time() in sleep:
            # Always the same image and nothing to fetch, so the panel rests too.
            image = render_sleep()
        else:
            image = await self._render_dashboard()
        changed = self._state.set(image_to_frame(to_panel(image, self._config.rotation)))
        self._state.touch()
        if changed:
            _LOGGER.info("New frame %s", self._state.etag)
            if self._notify is not None:
                try:
                    await self._notify()
                except Exception as err:  # noqa: BLE001 - the device also polls, so not fatal
                    _LOGGER.warning("Could not notify device: %s", err)
        return changed

    async def _render_dashboard(self) -> Image.Image:
        await self._refresh_weather()
        nowcast = await self._refresh_nowcast()
        await self._refresh_message()
        if not self._message:  # a message replaces the departures
            await self._refresh_departures()
        departures = self._departures
        if departures is None and self._config.quays:
            departures = ()  # configured but never fetched: show "unavailable"
        return render_dashboard(
            datetime.now(self._tz),
            self._weather,
            self._weather_error,
            nowcast,
            self._nowcast_error,
            departures,
            self._departures_error,
            self._config.show_credits,
            self._message,
        )

    async def run(self) -> None:
        interval = self._config.render_interval
        while True:
            try:
                await self.render_once()
            except Exception:
                _LOGGER.exception("Render failed")
            self._state.touch()  # failed renders are logged; only a hang counts as unhealthy
            # Wake just after the next interval boundary (e.g. the start of a minute).
            now = datetime.now(self._tz).timestamp()
            await asyncio.sleep(interval - (now % interval) + 0.5)


async def serve(config: Config) -> None:
    state = FrameState(rotation=config.rotation, stale_after=max(300, 3 * config.render_interval))

    async with aiohttp.ClientSession() as session:
        ha = HomeAssistant(session, config.ha_url, config.ha_token) if config.ha_url and config.ha_token else None

        # Start serving first, so /healthz answers while we wait for Home Assistant.
        runners = [await _start(create_app(state, preview=config.ingress_port is None), config.port)]
        _LOGGER.info("Serving frames on port %d", config.port)
        if config.ingress_port is not None:
            runners.append(await _start(create_ingress_app(state, config.ingress_allowed), config.ingress_port))
            _LOGGER.info("Serving the preview to Home Assistant's ingress on port %d", config.ingress_port)
        try:
            if ha is not None and (config.latitude is None or config.longitude is None):
                location = await ha.wait_for_location()
                config = replace(
                    config, latitude=location.latitude, longitude=location.longitude, timezone=location.timezone
                )
                _LOGGER.info("Using the home location from Home Assistant (time zone %s)", location.timezone)
            if config.latitude is None or config.longitude is None:
                _LOGGER.info("No location; weather and the rain graph are off")

            notify = None
            if config.fetch_action and ha is not None:
                action = config.fetch_action

                async def notify() -> None:
                    await ha.call_action(action)

            elif config.fetch_action:
                _LOGGER.warning("fetch_action is set but there is no Home Assistant connection; the device will poll")
            else:
                _LOGGER.info("No fetch_action; the device will pick up frames when it polls")

            read_message = None
            if config.message_entity and ha is not None:
                entity = config.message_entity

                async def read_message() -> str:
                    return await ha.message(entity)

            elif config.message_entity:
                _LOGGER.warning("message_entity is set but there is no Home Assistant connection; no messages")

            await Renderer(config, state, session, notify, read_message).run()
        finally:
            for runner in runners:
                await runner.cleanup()


async def _start(app: web.Application, port: int) -> web.AppRunner:
    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", port).start()
    return runner
