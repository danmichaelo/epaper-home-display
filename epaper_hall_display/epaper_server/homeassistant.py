"""Home Assistant's REST API: the home location, the message to show, and the
action that tells the ESP32 to fetch a new frame (through the ESPHome integration).

As an app, the server reaches it through the Supervisor's proxy at
http://supervisor/core with the app's SUPERVISOR_TOKEN. Run locally, give it
Home Assistant's URL and a long-lived access token.
"""

import asyncio
import logging
import re
from dataclasses import dataclass

import aiohttp

_LOGGER = logging.getLogger(__name__)

SUPERVISOR_CORE_URL = "http://supervisor/core"
ACTION_RE = re.compile(r"^([a-z0-9_]+)\.([a-z0-9_]+)$")
ENTITY_RE = ACTION_RE  # same form: "domain.name"
TIMEOUT = aiohttp.ClientTimeout(total=15)


@dataclass(frozen=True)
class Location:
    latitude: float
    longitude: float
    timezone: str


class HomeAssistant:
    def __init__(self, session: aiohttp.ClientSession, url: str, token: str) -> None:
        self._session = session
        self._url = url.rstrip("/")
        self._headers = {"Authorization": f"Bearer {token}"}

    async def location(self) -> Location:
        """The home location and time zone from Settings > System > General."""
        async with self._session.get(f"{self._url}/api/config", headers=self._headers, timeout=TIMEOUT) as resp:
            resp.raise_for_status()
            config = await resp.json()
        return Location(float(config["latitude"]), float(config["longitude"]), config["time_zone"])

    async def wait_for_location(self, first_delay: float = 2, max_delay: float = 60) -> Location:
        """location(), retried with a growing delay until Home Assistant answers."""
        delay = first_delay
        while True:
            try:
                return await self.location()
            except (aiohttp.ClientError, TimeoutError, KeyError, TypeError, ValueError) as err:
                reason = str(err) or type(err).__name__
                _LOGGER.warning("Could not read the home location from Home Assistant (%s); retrying", reason)
                await asyncio.sleep(delay)
                delay = min(delay * 2, max_delay)

    async def message(self, entity_id: str) -> str:
        """The state of an entity like "sensor.hall_message" as text to show; "" when it has none."""
        if ENTITY_RE.match(entity_id) is None:
            raise ValueError(f'entity must look like "domain.name", not {entity_id!r}')
        async with self._session.get(
            f"{self._url}/api/states/{entity_id}", headers=self._headers, timeout=TIMEOUT
        ) as resp:
            if resp.status == 404:
                raise LookupError(f"Home Assistant has no entity {entity_id}")
            resp.raise_for_status()
            state = (await resp.json())["state"]
        return "" if state in ("unknown", "unavailable") else " ".join(state.split())

    async def call_action(self, action: str) -> None:
        """Run an action like "esphome.epaper_hall_display_fetch_now"."""
        match = ACTION_RE.match(action)
        if match is None:
            raise ValueError(f'action must look like "domain.name", not {action!r}')
        domain, name = match.groups()
        url = f"{self._url}/api/services/{domain}/{name}"
        async with self._session.post(url, headers=self._headers, json={}, timeout=TIMEOUT) as resp:
            if resp.status == 400:
                # Home Assistant answers 400 for an action that doesn't exist.
                raise LookupError(f"Home Assistant has no action {action}; is the device added to ESPHome?")
            resp.raise_for_status()
        _LOGGER.debug("Called %s", action)
