"""Current weather from Open-Meteo (free, no API key)."""

from dataclasses import dataclass

import aiohttp

URL = "https://api.open-meteo.com/v1/forecast"

# WMO weather interpretation codes, simplified.
_CODES = {
    0: "Clear",
    1: "Mostly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Fog",
    51: "Drizzle",
    53: "Drizzle",
    55: "Drizzle",
    56: "Freezing drizzle",
    57: "Freezing drizzle",
    61: "Light rain",
    63: "Rain",
    65: "Heavy rain",
    66: "Freezing rain",
    67: "Freezing rain",
    71: "Light snow",
    73: "Snow",
    75: "Heavy snow",
    77: "Snow grains",
    80: "Rain showers",
    81: "Rain showers",
    82: "Heavy showers",
    85: "Snow showers",
    86: "Snow showers",
    95: "Thunderstorm",
    96: "Thunderstorm",
    99: "Thunderstorm",
}


@dataclass(frozen=True)
class Weather:
    temperature_c: float
    wind_ms: float
    description: str


async def fetch_weather(session: aiohttp.ClientSession, latitude: float, longitude: float) -> Weather:
    params = {
        "latitude": str(latitude),
        "longitude": str(longitude),
        "current": "temperature_2m,wind_speed_10m,weather_code",
        "wind_speed_unit": "ms",
    }
    timeout = aiohttp.ClientTimeout(total=10)
    async with session.get(URL, params=params, timeout=timeout) as resp:
        resp.raise_for_status()
        current = (await resp.json())["current"]
    return Weather(
        temperature_c=float(current["temperature_2m"]),
        wind_ms=float(current["wind_speed_10m"]),
        description=_CODES.get(int(current["weather_code"]), "Unknown"),
    )
