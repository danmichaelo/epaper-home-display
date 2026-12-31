"""Current weather from Open-Meteo (free, no API key)."""

from dataclasses import dataclass

import aiohttp

URL = "https://api.open-meteo.com/v1/forecast"

# WMO weather interpretation codes, simplified, in Norwegian Bokmål (yr.no's wording).
_CODES = {
    0: "Klarvær",
    1: "Lettskyet",
    2: "Delvis skyet",
    3: "Skyet",
    45: "Tåke",
    48: "Tåke",
    51: "Yr",
    53: "Yr",
    55: "Yr",
    56: "Underkjølt yr",
    57: "Underkjølt yr",
    61: "Lett regn",
    63: "Regn",
    65: "Kraftig regn",
    66: "Underkjølt regn",
    67: "Underkjølt regn",
    71: "Lett snø",
    73: "Snø",
    75: "Kraftig snø",
    77: "Kornsnø",
    80: "Regnbyger",
    81: "Regnbyger",
    82: "Kraftige regnbyger",
    85: "Snøbyger",
    86: "Snøbyger",
    95: "Torden",
    96: "Torden",
    99: "Torden",
}


@dataclass(frozen=True)
class Weather:
    temperature_c: float
    wind_ms: float
    description: str


async def fetch_weather(session: aiohttp.ClientSession, latitude: float, longitude: float, url: str = URL) -> Weather:
    params = {
        # 4 decimals (about 10 m) is plenty for weather; don't send more.
        "latitude": f"{latitude:.4f}",
        "longitude": f"{longitude:.4f}",
        "current": "temperature_2m,wind_speed_10m,weather_code",
        "wind_speed_unit": "ms",
    }
    timeout = aiohttp.ClientTimeout(total=10)
    async with session.get(url, params=params, timeout=timeout) as resp:
        resp.raise_for_status()
        current = (await resp.json())["current"]
    return Weather(
        temperature_c=float(current["temperature_2m"]),
        wind_ms=float(current["wind_speed_10m"]),
        description=_CODES.get(int(current["weather_code"]), "Ukjent"),
    )
