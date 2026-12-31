"""Precipitation nowcast (next ~2 hours, 5-minute steps) from MET Norway, the data behind yr.no.

API: https://api.met.no/weatherapi/nowcast/2.0/documentation
Terms (https://api.met.no/doc/TermsOfService), which this client follows:
  * identify yourself with a User-Agent that includes contact information
  * use at most 4 decimals in coordinates
  * respect Expires, and send If-Modified-Since when re-requesting
  * credit MET Norway as the data source
Coverage: the Nordic area (radar based).
"""

import email.utils
import logging
import time
from dataclasses import dataclass
from datetime import datetime

import aiohttp

_LOGGER = logging.getLogger(__name__)

URL = "https://api.met.no/weatherapi/nowcast/2.0/complete"
MIN_REFRESH_SECONDS = 60  # never poll faster than this, whatever Expires says


@dataclass(frozen=True)
class Nowcast:
    updated_at: datetime
    radar_ok: bool
    # (time, precipitation rate in mm/h), in time order, 5 minutes apart
    steps: tuple[tuple[datetime, float], ...]


def _parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value)


def parse_nowcast(payload: dict) -> Nowcast:
    props = payload["properties"]
    meta = props["meta"]
    steps = []
    for entry in props["timeseries"]:
        rate = entry["data"]["instant"]["details"].get("precipitation_rate")
        if rate is not None:
            steps.append((_parse_time(entry["time"]), float(rate)))
    return Nowcast(
        updated_at=_parse_time(meta["updated_at"]),
        radar_ok=meta.get("radar_coverage") == "ok",
        steps=tuple(steps),
    )


class NowcastClient:
    """Fetches the nowcast for one location, caching it as long as MET Norway allows."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        latitude: float,
        longitude: float,
        user_agent: str,
        url: str = URL,
    ) -> None:
        self._session = session
        self._params = {"lat": f"{latitude:.4f}", "lon": f"{longitude:.4f}"}
        self._headers = {"User-Agent": user_agent}
        self._url = url
        self._nowcast: Nowcast | None = None
        self._last_modified: str | None = None
        self._next_fetch = 0.0  # time.monotonic() deadline

    @property
    def cached(self) -> Nowcast | None:
        return self._nowcast

    async def get(self) -> Nowcast | None:
        """Return the latest nowcast, fetching only when the cached copy has expired.

        Raises on network/HTTP errors; the previous value stays cached.
        """
        if self._nowcast is not None and time.monotonic() < self._next_fetch:
            return self._nowcast

        headers = dict(self._headers)
        if self._last_modified and self._nowcast is not None:
            headers["If-Modified-Since"] = self._last_modified
        timeout = aiohttp.ClientTimeout(total=10)
        try:
            async with self._session.get(self._url, params=self._params, headers=headers, timeout=timeout) as resp:
                self._schedule_next(resp.headers.get("Expires"))
                if resp.status == 304:
                    return self._nowcast
                if resp.status == 203:
                    _LOGGER.warning("MET Norway: this API version is deprecated (HTTP 203)")
                resp.raise_for_status()
                payload = await resp.json()
                self._last_modified = resp.headers.get("Last-Modified")
        except Exception:
            # Back off a minute before retrying after an error.
            self._next_fetch = time.monotonic() + MIN_REFRESH_SECONDS
            raise
        self._nowcast = parse_nowcast(payload)
        return self._nowcast

    def _schedule_next(self, expires: str | None) -> None:
        wait = MIN_REFRESH_SECONDS
        if expires:
            try:
                expires_at = email.utils.parsedate_to_datetime(expires).timestamp()
                wait = max(wait, expires_at - time.time())
            except (TypeError, ValueError):
                pass
        self._next_fetch = time.monotonic() + wait
